import os
import time
import logging
from logging.handlers import TimedRotatingFileHandler
from datetime import datetime, timezone

import torch
from dotenv import load_dotenv, find_dotenv
from transformers import AutoProcessor, BitsAndBytesConfig
from transformers import Qwen2VLForConditionalGeneration, Qwen2_5_VLForConditionalGeneration
from qwen_vl_utils import process_vision_info
import oss2
from elasticsearch import Elasticsearch
from elasticsearch.exceptions import ConnectionError, NotFoundError

# =========================
# ENV + Config
# =========================
load_dotenv(find_dotenv())



# Alibaba OSS
ALIBABA_ACCESS_KEY_ID = os.getenv('ALIBABA_ACCESS_KEY_ID')
ALIBABA_ACCESS_KEY_SECRET = os.getenv('ALIBABA_ACCESS_KEY_SECRET')
ALIBABA_ENDPOINT = os.getenv('ALIBABA_ENDPOINT')
ALIBABA_BUCKET = os.getenv('ALIBABA_BUCKET')
# OSS client setup
import oss2
auth = oss2.Auth(ALIBABA_ACCESS_KEY_ID, ALIBABA_ACCESS_KEY_SECRET)
oss_client = oss2.Bucket(auth, ALIBABA_ENDPOINT, ALIBABA_BUCKET)

from langchain_openai import ChatOpenAI
ALIBABA_CLOUD_STUDIO_API_KEY =  os.getenv('ALIBABA_CLOUD_STUDIO_API_KEY')
ALIBABA_CLOUD_STUDIO_BASE_URL =  os.getenv('ALIBABA_CLOUD_STUDIO_BASE_URL')
ALIBABA_CLOUD_STUDIO_VL_MODEL =  os.getenv('ALIBABA_CLOUD_STUDIO_VL_MODEL')
# llm = ChatOpenAI(
#     api_key=ALIBABA_CLOUD_STUDIO_API_KEY, 
#     base_url=ALIBABA_CLOUD_STUDIO_BASE_URL, 
#     model=ALIBABA_CLOUD_STUDIO_VL_MODEL
#     )

from openai import OpenAI

client = OpenAI(
    # 若没有配置环境变量，请用百炼API Key将下行替换为：api_key="sk-xxx",
    # 新加坡和北京地域的API Key不同。获取API Key：https://www.alibabacloud.com/help/zh/model-studio/get-api-key
    api_key=ALIBABA_CLOUD_STUDIO_API_KEY,
    # 以下为新加坡地域base_url，若使用北京地域的模型，需将base_url替换为：https://dashscope.aliyuncs.com/compatible-mode/v1
    base_url=ALIBABA_CLOUD_STUDIO_BASE_URL,
)


# Elasticsearch
ELASTICSEARCH_HOST = os.getenv('ELASTICSEARCH_INTERNAL_HOST')
ELASTICSEARCH_USER = os.getenv('ELASTICSEARCH_USER')
ELASTICSEARCH_PASSWORD = os.getenv('ELASTICSEARCH_PASSWORD')
INDEX_FRAMES = os.getenv('INDEX_FRAMES')

# Paths
LOCAL_DOWNLOAD_PATH = os.getenv('LOCAL_DOWNLOAD_PATH', './downloads')
LOG_DIR = os.getenv('LOG_DIR', './logs')

# Model/Inference config
MODEL_ID = os.getenv('MODEL_ID', 'Qwen/Qwen2.5-VL-3B-Instruct')
MAX_NEW_TOKENS = int(os.getenv('MAX_NEW_TOKENS', '160'))
TEMPERATURE = float(os.getenv('GENERATION_TEMP', '0.0'))  # deterministic default
TOP_P = float(os.getenv('TOP_P', '0.9'))
TOP_K = int(os.getenv('TOP_K', '50'))
DO_SAMPLE = os.getenv('DO_SAMPLE', 'false').lower() == 'true'

# Quantization toggles
LOAD_IN_4BIT = os.getenv('LOAD_IN_4BIT', 'false').lower() == 'true'
LOAD_IN_8BIT = os.getenv('LOAD_IN_8BIT', 'false').lower() == 'true'
TORCH_COMPILE = os.getenv('TORCH_COMPILE', 'false').lower() == 'true'

# Pixels (Qwen VL needs these)
min_pixels = 256 * 28 * 28
max_pixels = 1280 * 28 * 28

# Prompt
olympic_frame_prompt = (
    "Write a short description of this image, including any text elements, TV graphics, or bib numbers if they are present."  
)

# =========================
# Logging (hourly rotation)
# =========================
os.makedirs(LOG_DIR, exist_ok=True)
logger = logging.getLogger("vl_pipeline")
logger.setLevel(logging.INFO)

file_handler = TimedRotatingFileHandler(
    filename=os.path.join(LOG_DIR, "vl_pipeline.log"),
    when='H',
    interval=1,
    backupCount=168,  # ~1 week
    utc=True
)
fmt = logging.Formatter(
    fmt="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
file_handler.setFormatter(fmt)
logger.addHandler(file_handler)

console_handler = logging.StreamHandler()
console_handler.setFormatter(fmt)
logger.addHandler(console_handler)

# =========================
# Helpers
# =========================
class Timer:
    def __init__(self, name):
        self.name = name
        self.t0 = None
    def __enter__(self):
        self.t0 = time.perf_counter()
        return self
    def __exit__(self, exc_type, exc, tb):
        dt = time.perf_counter() - self.t0
        logger.info(f"{self.name} took {dt:.3f}s")

def connect_to_db():
    return Elasticsearch([ELASTICSEARCH_HOST], basic_auth=(ELASTICSEARCH_USER, ELASTICSEARCH_PASSWORD))

def ensure_index(connection, index_name):
    if not connection.indices.exists(index=index_name):
        connection.indices.create(index=index_name)
        logger.info(f"Index '{index_name}' created.")

def start_job(connection, job_id):
    try:
        ensure_index(connection, INDEX_FRAMES)
        creation_date = datetime.now(tz=timezone.utc)
        connection.update(
            index=INDEX_FRAMES, id=job_id,
            body={"doc": {"status": 'vl_processing', "vl_start_time": creation_date}}
        )
        logger.info(f"Starting job {job_id}")
    except Exception as e:
        logger.exception(f"Error start_job {job_id}: {e}")

def end_job(connection, job_id):
    try:
        ensure_index(connection, INDEX_FRAMES)
        creation_date = datetime.now(tz=timezone.utc)
        connection.update(
            index=INDEX_FRAMES, id=job_id,
            body={"doc": {"status": 'vl_finished', "vl_end_time": creation_date}}
        )
        logger.info(f"Ending job {job_id}")
    except Exception as e:
        logger.exception(f"Error end_job {job_id}: {e}")

def update_job_status(connection, job_id, new_status):
    try:
        ensure_index(connection, INDEX_FRAMES)
        connection.update(index=INDEX_FRAMES, id=job_id, body={"doc": {"status": new_status}})
        logger.info(f"Job {job_id} status -> {new_status}")
    except Exception as e:
        logger.exception(f"Error update_job_status {job_id}: {e}")

def update_vl_text(connection, job_id, text):
    try:
        ensure_index(connection, INDEX_FRAMES)
        connection.update(index=INDEX_FRAMES, id=job_id, body={"doc": {"vl_text": text}})
        logger.info(f"Saved vl_text for {job_id} ({len(text)} chars)")
    except Exception as e:
        logger.exception(f"Error update_vl_text {job_id}: {e}")

def download_file_from_oss(oss_path, local_file_path) -> bool:
    auth = oss2.Auth(ALIBABA_ACCESS_KEY_ID, ALIBABA_ACCESS_KEY_SECRET)
    bucket = oss2.Bucket(auth, ALIBABA_ENDPOINT, ALIBABA_BUCKET)
    try:
        with Timer(f"OSS download {oss_path}"):
            result = bucket.get_object(oss_path)
            os.makedirs(os.path.dirname(local_file_path), exist_ok=True)
            with open(local_file_path, 'wb') as f:
                f.write(result.read())
        logger.info(f"Downloaded {oss_path} -> {local_file_path}")
        return True
    except Exception as e:
        logger.exception(f"Error downloading {oss_path}: {e}")
        return False

# =========================
# Model (lazy init)
# =========================
processor = None
model = None

def init_model_once():
    global processor, model
    if model is not None:
        return

    logger.info(f"Loading model: {MODEL_ID}")

    quant_cfg = None
    if LOAD_IN_4BIT or LOAD_IN_8BIT:
        try:
            quant_cfg = BitsAndBytesConfig(
                load_in_4bit=LOAD_IN_4BIT,
                load_in_8bit=(LOAD_IN_8BIT and not LOAD_IN_4BIT),
                bnb_4bit_use_double_quant=True,
                bnb_4bit_quant_type="nf4",
                bnb_4bit_compute_dtype=torch.bfloat16,
            )
            logger.info(f"Using bitsandbytes quant (4bit={LOAD_IN_4BIT}, 8bit={LOAD_IN_8BIT})")
        except Exception as e:
            logger.warning(f"bitsandbytes unavailable: {e}. Falling back to bf16/fp16.")

    # Perf toggles
    try:
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.set_float32_matmul_precision('high')
        torch.backends.cudnn.benchmark = True
    except Exception:
        pass

    # Processor
    processor = AutoProcessor.from_pretrained(
        MODEL_ID,
        min_pixels=min_pixels,
        max_pixels=max_pixels,
        torch_dtype=torch.bfloat16,
        attn_implementation="flash_attention_2",
    )

    # Model class
    model_cls = Qwen2_5_VLForConditionalGeneration if '2.5' in MODEL_ID else Qwen2VLForConditionalGeneration
    kwargs = {"torch_dtype": torch.bfloat16, "device_map": "auto"}
    if quant_cfg is not None:
        kwargs["quantization_config"] = quant_cfg

    model = model_cls.from_pretrained(MODEL_ID, **kwargs)
    model.config.use_cache = True

    if TORCH_COMPILE:
        try:
            model = torch.compile(model)
            logger.info("torch.compile enabled")
        except Exception as e:
            logger.warning(f"torch.compile failed: {e}")

    # Warmup
    try:
        with torch.inference_mode():
            dummy = [{"role": "user", "content": [{"type": "text", "text": "hi"}]}]
            text = processor.apply_chat_template(dummy, tokenize=False, add_generation_prompt=True)
            inputs = processor(text=[text], return_tensors="pt", padding=True)
            inputs = {k: v.to(model.device) for k, v in inputs.items()}
            _ = model.generate(**inputs, max_new_tokens=8)
        logger.info("Warmup complete")
    except Exception as e:
        logger.warning(f"Warmup skipped: {e}")

# =========================
# Inference (single item)
# =========================
@torch.inference_mode()
@torch.inference_mode()
def describe_single(local_file_path: str, prompt: str, timecode:str) -> str:
    

    messages = [{
        "role": "user",
        "content": [
            {"type": "image", "image": local_file_path},
            {"type": "text", "text": prompt},
        ],
    }]

    with Timer(f"Preprocess item for {timecode}"):
        text = processor.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        image_inputs, video_inputs = process_vision_info(messages)

        processor_kwargs = dict(
            text=[text],
            images=[image_inputs],
            padding=True,
            return_tensors="pt",
        )
        # ✅ only include videos if present
        if video_inputs is not None:
            processor_kwargs["videos"] = [video_inputs]

        inputs = processor(**processor_kwargs)
        inputs = {k: v.to(model.device) for k, v in inputs.items()}

    gen_kwargs = {"max_new_tokens": MAX_NEW_TOKENS, "do_sample": DO_SAMPLE}
    if DO_SAMPLE:
        gen_kwargs.update(dict(temperature=TEMPERATURE, top_p=TOP_P, top_k=TOP_K))

    with Timer(f"Inference for {timecode}"):
        out = model.generate(**inputs, **gen_kwargs)

    trimmed = out[0][len(inputs["input_ids"][0]):]
    text_out = processor.batch_decode([trimmed], skip_special_tokens=True, clean_up_tokenization_spaces=False)[0]
    return text_out



def describe_single_online(oss_path_url: str, prompt: str, timecode:str) -> str:
    messages = [{
        "role": "user",
        "content": [
            {"type": "image_url", "image_url": oss_path_url},
            {"type": "text", "text": prompt},
        ],
    }]
    with Timer(f"Inference for {timecode}"):
        # response = llm.invoke(messages)
        
        completion = client.chat.completions.create(
            model=ALIBABA_CLOUD_STUDIO_VL_MODEL, 
            messages=messages
        )
    return completion.choices[0].message.content


# =========================
# Job loop (process 1)
# =========================
def fetch_one_pending(conn):
    query = {
        "query": {"term": {"status.keyword": "Pending"}},
        "sort": [{"creation_date": {"order": "asc"}}],
        "size": 1
    }
    with Timer("ES search pending (1)"):
        res = conn.search(index=INDEX_FRAMES, body=query)
    hits = res.get("hits", {}).get("hits", [])
    return hits[0] if hits else None

def process_pending_jobs_one_by_one():
    # os.makedirs(LOCAL_DOWNLOAD_PATH, exist_ok=True)
    conn = connect_to_db()

    try:
        job = fetch_one_pending(conn)
        if not job:
            logger.info("No frames to process. Sleeping 1s...")
            time.sleep(1)
            return

        job_id = job["_id"]
        src = job["_source"]
        oss_path = src["oss_path"]
        timecode = src["timecode"]
        prompt = src.get("prompt", olympic_frame_prompt)
        # local_fp = os.path.join(LOCAL_DOWNLOAD_PATH, os.path.basename(oss_path))

        start_job(conn, job_id)

        # if not download_file_from_oss(oss_path, local_fp):
        #     update_job_status(conn, job_id, "vl_failed_download")
        #     end_job(conn, job_id)
        #     return
        
        # get oss temp url        
        oss_path_url = oss_client.sign_url('GET', oss_path, expires=3600, slash_safe=True)


        # Inference
        try:
            with Timer(f"Inference pipeline for {job_id}"):
                # output_text = describe_single(local_fp, prompt, timecode)
                output_text = describe_single_online(oss_path_url, prompt, timecode)
                print(f"oss_path_url: {oss_path_url} {output_text}")
                
        except Exception as e:
            logger.exception(f"Generation failed for {job_id}: {e}")
            update_job_status(conn, job_id, "vl_failed_generation")
            # keep file for debugging
            return

        # Save and finish
        update_vl_text(conn, job_id, str(output_text))
        end_job(conn, job_id)

        # Cleanup local file AFTER success
        # try:
            # if os.path.exists(local_fp):
                # os.remove(local_fp)
                # logger.info(f"Deleted local file {local_fp}")
        # except Exception as e:
            # logger.warning(f"Could not delete {local_fp}: {e}")

    except ConnectionError:
        logger.exception("Failed to connect to Elasticsearch. Backing off 10s")
        time.sleep(10)
    except NotFoundError:
        logger.exception(f"Index '{INDEX_FRAMES}' not found and could not be created.")
        time.sleep(10)
    except Exception as e:
        logger.exception(f"Unexpected error in process_pending_jobs_one_by_one: {e}")
        time.sleep(10)

# =========================
# Main
# =========================
if __name__ == "__main__":
    logger.info("Starting VL pipeline service (single-item mode)")
    # init_model_once()
    while True:
        process_pending_jobs_one_by_one()

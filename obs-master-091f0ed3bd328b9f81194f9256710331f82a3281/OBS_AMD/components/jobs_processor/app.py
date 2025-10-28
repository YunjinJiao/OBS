import xml.etree.ElementTree as ET
import os
from dotenv import load_dotenv, find_dotenv
from datetime import datetime, timedelta, timezone
import uuid
from zoneinfo import ZoneInfo
import time
from enum import Enum
import json
from langchain_openai import ChatOpenAI
from langchain import hub
from langchain_elasticsearch import ElasticsearchStore
from langchain_core.documents import Document
from langchain_core.output_parsers import JsonOutputParser
from langchain_openai import OpenAIEmbeddings
from langchain_community.embeddings import DashScopeEmbeddings

from elasticsearch import Elasticsearch
from elasticsearch.exceptions import ConnectionError, NotFoundError
from elasticsearch import helpers
from zoneinfo import ZoneInfo
import sys
import logging
from typing import Any, Dict, List, Tuple
import platform

# Configure logging
logging.basicConfig(
    level=logging.INFO,  # Set minimum log level
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger("jobs_processor")
logging.getLogger("urllib3").setLevel(logging.CRITICAL)
logging.getLogger("requests").setLevel(logging.CRITICAL)
logging.getLogger("elastic_transport").setLevel(logging.CRITICAL)
logging.getLogger("httpx").setLevel(logging.CRITICAL)

# Load environment variables from .env
load_dotenv(find_dotenv())
if platform.system().lower() == 'windows':
    # Windows color
    os.system('color')


# ElasticSearch credentials
ELASTICSEARCH_HOST = os.getenv('ELASTICSEARCH_HOST')
ELASTICSEARCH_USER = os.getenv('ELASTICSEARCH_USER')
ELASTICSEARCH_PASSWORD = os.getenv('ELASTICSEARCH_PASSWORD')
TIMEZONE = os.getenv('TIMEZONE')
STREAM_ID = os.getenv('STREAM_ID')
USE_LOCALTIME = os.getenv('BDF_USE_CURRENT_TIME_AS_TIMECODE') == "True"
# Indexes
INDEX_FRAMES = os.getenv('INDEX_FRAMES')
INDEX_VIDEOSESSIONS = os.getenv('INDEX_VIDEOSESSIONS')
INDEX_EVENT_UNITS = os.getenv('INDEX_EVENT_UNITS')
INDEX_NEWS = os.getenv('INDEX_NEWS')
INDEX_RAW_NEWS = os.getenv('INDEX_RAW_NEWS')
INDEX_TRANSCRIPTIONS = os.getenv('INDEX_TRANSCRIPTIONS')
INDEX_VIDEOLOGS = os.getenv('INDEX_VIDEOLOGS')
INDEX_ARCHIVE_VIDEOLOGS = os.getenv('INDEX_ARCHIVE_VIDEOLOGS')
STREAM_ID= os.getenv('STREAM_ID')
OPENAI_API_KEY = os.getenv('OPENAI_API_KEY')
ALIBABA_CLOUD_STUDIO_API_KEY =  os.getenv('ALIBABA_CLOUD_STUDIO_API_KEY')
ALIBABA_CLOUD_STUDIO_BASE_URL =  os.getenv('ALIBABA_CLOUD_STUDIO_BASE_URL')
ALIBABA_CLOUD_STUDIO_LLM_MODEL =  os.getenv('ALIBABA_CLOUD_STUDIO_LLM_MODEL')
ALIBABA_CLOUD_STUDIO_EMBEDDING_MODEL =  os.getenv('ALIBABA_CLOUD_STUDIO_EMBEDDING_MODEL')

# Langsmith traces
# os.environ["LANGCHAIN_TRACING_V2"]="true"
# os.environ["LANGCHAIN_PROJECT"]="AMD-JOBS-PROCESSOR"

# Embeddings
# ChatOpenAI.api_key = OPENAI_API_KEY
# embeddings = OpenAIEmbeddings(model="text-embedding-3-large", openai_api_key = OPENAI_API_KEY)
embeddings = DashScopeEmbeddings(dashscope_api_key=ALIBABA_CLOUD_STUDIO_API_KEY, model=ALIBABA_CLOUD_STUDIO_EMBEDDING_MODEL)


# Global vars
DATE_FORMAT = "%Y-%m-%d %H:%M:%S.%f"
UNIQUE_SESSION_ID = str(uuid.uuid4())
MIN_DATETIME = "1990-01-01T01:00:00Z"
SEGMENT_DURATION = 20
SEGMENT_PROCESSING_DELAY = 10
results = []
participants_dict = []

# Init AI related things
llm = ChatOpenAI(api_key=ALIBABA_CLOUD_STUDIO_API_KEY, base_url=ALIBABA_CLOUD_STUDIO_BASE_URL, model=ALIBABA_CLOUD_STUDIO_LLM_MODEL)

elastic_vector_search = ElasticsearchStore(es_url=ELASTICSEARCH_HOST, index_name=INDEX_NEWS, embedding=embeddings, es_user=ELASTICSEARCH_USER, es_password=ELASTICSEARCH_PASSWORD)

# Database connection function
def connect_to_db():
    conn = Elasticsearch([ELASTICSEARCH_HOST],basic_auth=(ELASTICSEARCH_USER, ELASTICSEARCH_PASSWORD))
    return conn

def process_jobs():
    conn = connect_to_db()
    INDEX_NAME = INDEX_VIDEOSESSIONS

    allowed_prompts = [] # ["job_vs_summary","job_vs_best_moments"]  # <- your allowed prompts

    query = {
        "query": {
            "bool": {
                "filter": [
                    {"term": {"status.keyword": "OFF"}}
                ],
                "should": [
                    {"bool": {"must_not": [{"term": {"jobs.prompt.keyword": prompt}}]}}
                    for prompt in allowed_prompts
                ],
                "minimum_should_match": 1
            }
        }
    }

    vs_with_pending_jobs = conn.search(index=INDEX_NAME, body=query)

    start = time.time()

    for videosession in vs_with_pending_jobs["hits"]["hits"]:
        videosession_id = videosession['_id']
        jobs = (videosession.get("_source") or {}).get("jobs", [])
        # collect the prompts that exist in the doc
        doc_prompts = {j.get("prompt") for j in jobs if isinstance(j, dict) and "prompt" in j}
        # difference: allowed but not in doc_prompts
        missing = [p for p in allowed_prompts if p not in doc_prompts]
        for prompt in missing:
            get_summary(conn, datetime.now(), videosession_id, prompt)
    
    end = time.time()
    # processing time
    elapsed_seconds = end - start
    adjusted_seconds = max(0, SEGMENT_DURATION - elapsed_seconds)
    logging.info(f"Waiting: {adjusted_seconds} secs") 
    time.sleep(adjusted_seconds)


def get_news_count(conn,videosession_id):
    #get current db as specified in the header
    # Get the input question from the request JSON body
    INDEX_NAME = INDEX_NEWS
    query = {
        "query": {
            "match": {
                    "metadata.videosession_id": videosession_id  
            }
        }
    }
    response = conn.count(index=INDEX_NAME, body=query)
    return response["count"]  

def get_transcriptions_count(conn,videosession_id):
    #get current db as specified in the header
    # Get the input question from the request JSON body
    INDEX_NAME = INDEX_TRANSCRIPTIONS
    query = {
        "query": {
            "match": {
                    "videosession_id": videosession_id  
            }
        }
    }
    response = conn.count(index=INDEX_NAME, body=query)
    return response["count"]  


def get_transcriptions_count(conn,videosession_id):
    #get current db as specified in the header
    # Get the input question from the request JSON body
    INDEX_NAME = INDEX_TRANSCRIPTIONS
    query = {
        "query": {
            "match": {
                    "videosession_id": videosession_id  
            }
        }
    }
    response = conn.count(index=INDEX_NAME, body=query)
    return response["count"] 

def get_frames_count(conn,videosession_id):
    #get current db as specified in the header
    # Get the input question from the request JSON body
    INDEX_NAME = INDEX_FRAMES
    query = {
        "query": {
            "match": {
                    "videosession_id": videosession_id  
            }
        }
    }
    response = conn.count(index=INDEX_NAME, body=query)
    return response["count"] 

def get_frames_pending(conn,videosession_id):
    #get current db as specified in the header
    # Get the input question from the request JSON body
    INDEX_NAME = INDEX_FRAMES
    query = {
        "query": {
            "bool": {
            "must": {
                "match": {
                "videosession_id": videosession_id
                }
            },
            "filter": {
                "term": {
                "status": "pending"
                }
            }
            }
        }
        }
    response = conn.count(index=INDEX_NAME, body=query)
    return response["count"] 

def process_periodic_jobs():
    conn = connect_to_db()
    INDEX_NAME = INDEX_VIDEOSESSIONS

    query = {
        "query": {
            "bool": {
                "filter": [
                    {"term": {"status.keyword": "OFF"}}
                ]
            }
        },
            "size": 5000
    }

    vs_with_pending_jobs = conn.search(index=INDEX_NAME, body=query)

    start = time.time()

    for videosession in vs_with_pending_jobs["hits"]["hits"]:
        videosession_id = videosession['_id']
        pending_frames = get_frames_pending(conn, videosession_id)
        news_count = get_news_count(conn, videosession_id)
        frames_count =  get_frames_count(conn, videosession_id)
        transcriptions_count = get_transcriptions_count(conn, videosession_id)

        stats = {
            "news_count": news_count,
            "frames_count": frames_count,
            "pending_frames": pending_frames,
            "transcriptions_count": transcriptions_count,
            "updated_on": datetime.now().replace(tzinfo=None)
        }

        logger.info (f"Periodict stats calculation for videosession {videosession_id}")
        logger.info (stats)
        
        conn.update(
            index=INDEX_VIDEOSESSIONS,
            id=videosession_id,
            body={
                "doc": {
                    "stats": stats
                }
            }
        )
        
        
    


def get_summary(conn, news_start_time, videosession_id, prompt_name):

    start_time = time.time()
    logging.info (f"Creating content for vs {videosession_id} with prompt {prompt_name}...")

    query = {
        "_source": ["metadata.timecode", "metadata.summary"],
        "query": {
            "bool": {
                "must": [
                    {"term": {"metadata.videosession_id": videosession_id}}
                ]
            }
        },
        "sort": [
            {"metadata.timestamp": {"order": "desc"}}  
        ],
            "size": 1000
    }

    response = conn.search(index=INDEX_NEWS, body=query)

    if len(response["hits"]["hits"])>10:

        context = "\n".join(f"{item_elem['_source']['metadata']['timecode']}: {item_elem['_source']['metadata']['summary']}" for item_elem in response["hits"]["hits"])
        parameters = {
            "current_time": news_start_time,
            "context":  context
            }
        
        prompt = hub.pull(prompt_name)
        conversation = (prompt | llm  | JsonOutputParser()).with_config({"tags": [ALIBABA_CLOUD_STUDIO_LLM_MODEL]})

        result = conversation.invoke(parameters)

        print (f"------------------------------------------------------------------------")
        print (f"""{result["result"]}""")
        print (f"------------------------------------------------------------------------")

        finish_job(
            conn,
            doc_id=videosession_id,
            prompt=prompt_name,  # Pass the string, not the prompt object
            result=result["result"],
            status="finished"
        )

        # Stop the timer
        end_time = time.time()
        # Calculate and logging.info the elapsed time
        execution_time = end_time - start_time
        logging.info(f"Took {execution_time:.6f} seconds")

    else:
    
        print(f"No context information available for vs {videosession_id}")


def finish_job(conn, doc_id: str, prompt: str, result: str, status: str = "finished"):
    """
    Update or append a job entry in the jobs array for the given prompt.
    - If jobs is missing, creates it.
    - If a job with that prompt exists, updates its status, result, and time.
    - Otherwise, appends a new job object.
    Args:
        conn: Elasticsearch connection object.
        doc_id (str): Document ID to update.
        prompt (str): Prompt identifier for the job.
        result (str): Result string to store.
        status (str): Status string (default: "finished").
    """
    try:
        conn.update(
            index=INDEX_VIDEOSESSIONS,
            id=doc_id,
            retry_on_conflict=5,
            body={
                "script": {
                    "lang": "painless",
                    "source": """
                        if (ctx._source.jobs == null) {
                            ctx._source.jobs = new ArrayList();
                        }
                        boolean found = false;
                        for (job in ctx._source.jobs) {
                            if (job.containsKey('prompt') && job.prompt == params.prompt) {
                                job.status = params.status;
                                job.result = params.result;
                                job.time = params.time;
                                found = true;
                                break;
                            }
                        }
                        if (!found) {
                            def j = new HashMap();
                            j.prompt = params.prompt;
                            j.status = params.status;
                            j.result = params.result;
                            j.time = params.time;
                            ctx._source.jobs.add(j);
                        }
                    """,
                    "params": {
                        "prompt": prompt,
                        "status": status,
                        "result": result,
                        "time": datetime.now().isoformat(),
                    },
                }
            },
        )
        logger.info(f"Job '{prompt}' updated/appended for doc_id={doc_id} with status='{status}'.")
    except Exception as e:
        logger.error(f"Failed to update job '{prompt}' for doc_id={doc_id}: {e}")

if __name__ == '__main__':
    
    logging.info(f"Starting jobs_processor")

    while (True):
        try:
            process_periodic_jobs()
            process_jobs()    
        except Exception as e:
            logging.fatal(f"Fatal error in jobs_processor: {str(e)}")
            time.sleep(10)

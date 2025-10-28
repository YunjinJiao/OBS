
import asyncio
import sys
import time
# This example uses the sounddevice library to get an audio stream from the
# microphone. It's not a dependency of the project but can be installed with
# `pip install sounddevice`.
# import sounddevice
import os
import subprocess
import ffmpeg
from dotenv import load_dotenv,find_dotenv
from amazon_transcribe.client import TranscribeStreamingClient
from amazon_transcribe.handlers import TranscriptResultStreamHandler
from amazon_transcribe.model import TranscriptEvent
from pprint import pprint
import sys 
from datetime import datetime, timedelta, timezone
import uuid
from zoneinfo import ZoneInfo
from elasticsearch import Elasticsearch
from elasticsearch.exceptions import ConnectionError, NotFoundError




"""
Here's an example of a custom event handler you can extend to
process the returned transcription results as needed. This
handler will simply print the text out to your interpreter.
"""

# Load environment variables from .env
load_dotenv(find_dotenv())

import dashscope
dashscope.api_key = os.getenv('ALIBABA_CLOUD_STUDIO_API_KEY')
from dashscope.audio.asr import RecognitionCallback, RecognitionResult, Recognition


REGION = "eu-west-2" # Paris region does not allow streaming processing

RTMP_STREAM_URL = os.getenv('STREAM_URL')
AUDIO_SAMPLE_RATE = 16000  # AWS Transcribe expects 16 kHz audio

# ElasticSearch credentials
ELASTICSEARCH_HOST = os.getenv('ELASTICSEARCH_HOST')
ELASTICSEARCH_USER = os.getenv('ELASTICSEARCH_USER')
ELASTICSEARCH_PASSWORD = os.getenv('ELASTICSEARCH_PASSWORD')
TIMEZONE = os.getenv('TIMEZONE')
STREAM_ID = os.getenv('STREAM_ID')

# Indexes
INDEX_FRAMES = os.getenv('INDEX_FRAMES')
INDEX_VIDEOSESSIONS = os.getenv('INDEX_VIDEOSESSIONS')
INDEX_EVENT_UNITS = os.getenv('INDEX_EVENT_UNITS')
INDEX_NEWS = os.getenv('INDEX_NEWS')
INDEX_TRANSCRIPTIONS = os.getenv('INDEX_TRANSCRIPTIONS')
INDEX_VIDEOLOGS = os.getenv('INDEX_VIDEOLOGS')

session_id = str(uuid.uuid4())
default_status = "Pending"

# Database connection function
def connect_to_db():
    conn = Elasticsearch([ELASTICSEARCH_HOST],basic_auth=(ELASTICSEARCH_USER, ELASTICSEARCH_PASSWORD))
    return conn


# Insert data into SQL Server
def insert_transcription_into_db(session_id, job_id, creation_date, status, timecode, tr_start_time, tr_end_time, text):

    connection = connect_to_db()

    INDEX_NAME = INDEX_TRANSCRIPTIONS

    try:
        # Check if the index exists, create if it doesn't
        if not connection.indices.exists(index=INDEX_NAME):
            connection.indices.create(index=INDEX_NAME)
            print(f"Index '{INDEX_NAME}' created.")

        # Document to insert/update
        document = {
            "job_id": job_id,
            "session_id": session_id,
            "creation_date": creation_date,
            "timecode": timecode,
            "tr_start_time":tr_start_time,
            "tr_end_time":tr_end_time,
            "text":text,
            "stream_id": STREAM_ID
        }

        # Insert or update document by Id
        connection.index(
            index=INDEX_NAME,
            id=document["job_id"],  # Use the Id field as the document ID
            body=document
        )

    except ConnectionError:
        print("Failed to connect to Elasticsearch. Please check the configuration.")
    except NotFoundError:
        print(f"Index '{INDEX_NAME}' not found and could not be created.")
    except Exception as e:
        print(f"An error occurred: {e}")

subprocess.run(["ffmpeg", "-version"])

class MyHandler(TranscriptResultStreamHandler):
    """Handler to process transcription results."""

    async def handle_transcript_event(self, transcript_event: TranscriptEvent):
       
        for result in transcript_event.transcript.results:
            #pprint(vars(result))
            if not result.is_partial:
                id = str(uuid.uuid4())
                creation_date = datetime.now(tz=timezone.utc)
                timecode = datetime.now(ZoneInfo(TIMEZONE))
                print(f"\n{timecode}: {result.alternatives[0].transcript}")
                insert_transcription_into_db(session_id, id, creation_date, default_status, timecode, float(result.start_time), float(result.end_time), result.alternatives[0].transcript)



class MyHandler_AliababaCloud(RecognitionCallback):
    def __init__(self):
        self.transcripts = []
        
    # def on_open(self) -> None:
    #     print('RecognitionCallback open.')
        
    # def on_close(self) -> None:
    #     print('RecognitionCallback close.')
        
    # def on_complete(self) -> None:
    #     print('Transcription completed.')
        
    # def on_error(self, message) -> None:
    #     print(f'RecognitionCallback error: {message.message}')
    #     print(f'RecognitionCallback task_id: {message.request_id}')
        
    def on_event(self, result: RecognitionResult) -> None:
        sentence = result.get_sentence()
        if 'text' in sentence:
            if RecognitionResult.is_sentence_end(sentence):
                id = str(uuid.uuid4())
                creation_date = datetime.now(tz=timezone.utc)
                timecode = datetime.now(ZoneInfo(TIMEZONE))
                # print(f"\n{timecode}: {result.alternatives[0].transcript}")
                print(f"\n{timecode}: {sentence['text']}")
                insert_transcription_into_db(session_id, id, creation_date, default_status, timecode, float(sentence['begin_time']), float(sentence['end_time']), sentence['text'])
                
                
                
                
async def stream_audio_to_transcribe(rtmp_url):
    print ("Connecting to AlibabaCloud")
    
    handler = MyHandler_AliababaCloud()
    # 创建识别器
    recognition = Recognition(
        model='paraformer-realtime-v2',
        format='pcm',
        sample_rate=AUDIO_SAMPLE_RATE,
        language_hints=['en'],
        heartbeat=True,
        semantic_punctuation_enabled=True,
        callback=handler
    )
    recognition.start()
    
    process = (
        ffmpeg.input(RTMP_STREAM_URL, rtsp_transport="tcp")
        .output("pipe:1", format="s16le", acodec="pcm_s16le", ar=AUDIO_SAMPLE_RATE, ac=1)
        .global_args("-re", "-loglevel", "error")
        .run_async(pipe_stdout=True, pipe_stderr=False)
    )

    stream = None

    # Launch ffmpeg to capture audio
    try:    

        # We try to read one chunk
        if not process.stdout.read(4096):
            return

        # print ("Connecting to AWS")
        # client = TranscribeStreamingClient(region="eu-west-2")

        # Start the transcription stream
        # stream = await client.start_stream_transcription(
            # language_code="en-US",
            # media_sample_rate_hz=AUDIO_SAMPLE_RATE,
            # media_encoding="pcm",
        # )

        # Start transcription handler
        # handler = MyHandler(stream.output_stream)
        # handler_task = asyncio.create_task(handler.handle_events())

        print ("Reading chunks...")
        while True:
            # Read raw PCM data from ffmpeg
            audio_chunk = process.stdout.read(4096)
            sys.stdout.write(".")
            sys.stdout.flush()

            if not audio_chunk:
                break

            # Send audio chunk to Transcribe
            # await stream.input_stream.send_audio_event(audio_chunk)
            recognition.send_audio_frame(audio_chunk)
            
    except KeyboardInterrupt:

        print("Interrupted! Terminating process...")
        print ("Disconnecting from AlibabaCloud")
        # await stream.input_stream.end_stream()
        process.terminate()
        recognition.stop()
        print(f'[Metric] requestId: {recognition.get_last_request_id()}, first package delay ms: {recognition.get_first_package_delay()}, last package delay ms: {recognition.get_last_package_delay()}')
        sys.exit(0)        

    finally:
        # # End the audio stream
        # if (stream is not None):
        #     print ("Disconnecting from AWS")
        #     await stream.input_stream.end_stream()
        # Terminate ffmpeg process
        print ("No audio detected")
        process.terminate()


    # Wait for the handler to finish processing
    # await handler_task

simulation_start = datetime.now()
#initial_time = None

if __name__ == "__main__":
   
    while True:
        try:
            print (f"Processing audio for stream {STREAM_ID} in {RTMP_STREAM_URL}")
            asyncio.run(stream_audio_to_transcribe(RTMP_STREAM_URL))
            print("Waiting to restart 10s")
            time.sleep(10)              
        except Exception as e:
            print(f"Error: {e}")
          
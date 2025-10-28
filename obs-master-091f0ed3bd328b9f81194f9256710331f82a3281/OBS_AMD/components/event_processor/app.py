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

logging.getLogger("httpx").setLevel(logging.CRITICAL)
logging.getLogger("urllib3").setLevel(logging.CRITICAL)
logging.getLogger("requests").setLevel(logging.CRITICAL)
logging.getLogger("elastic_transport").setLevel(logging.CRITICAL)

logger = logging.getLogger("event_processor")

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
# OPENAI_API_KEY = os.getenv('OPENAI_API_KEY')
ALIBABA_CLOUD_STUDIO_API_KEY =  os.getenv('ALIBABA_CLOUD_STUDIO_API_KEY')
ALIBABA_CLOUD_STUDIO_BASE_URL =  os.getenv('ALIBABA_CLOUD_STUDIO_BASE_URL')
ALIBABA_CLOUD_STUDIO_LLM_MODEL =  os.getenv('ALIBABA_CLOUD_STUDIO_LLM_MODEL')
ALIBABA_CLOUD_STUDIO_EMBEDDING_MODEL =  os.getenv('ALIBABA_CLOUD_STUDIO_EMBEDDING_MODEL')

# Langsmith traces
# os.environ["LANGCHAIN_TRACING_V2"]="false"
# os.environ["LANGCHAIN_PROJECT"]="AMD-EVENT-PROCESSOR"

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
prompt = hub.pull("vldb_complete_2")
conversation = (prompt | llm  | JsonOutputParser()).with_config({"tags": [ALIBABA_CLOUD_STUDIO_LLM_MODEL]})
elastic_vector_search = ElasticsearchStore(es_url=ELASTICSEARCH_HOST, index_name=INDEX_NEWS, embedding=embeddings, es_user=ELASTICSEARCH_USER, es_password=ELASTICSEARCH_PASSWORD)

# Database connection function
def connect_to_db():
    conn = Elasticsearch([ELASTICSEARCH_HOST],basic_auth=(ELASTICSEARCH_USER, ELASTICSEARCH_PASSWORD))
    return conn

def get_vs_current_events(conn, videosession_id):
    
    videosession = conn.get(index=INDEX_VIDEOSESSIONS, id=videosession_id)
    events = []

    if ("sport_content" in videosession['_source']):
        query = {
            "query": {
                "bool": {
                        "filter": [
                            {"terms": {"_id": videosession['_source']['sport_content']}},
                            {"terms": {"current_status.keyword": ["RUNNING", "GETTING_READY","SCHEDULED_BREAK", "FINISHED"]}}
                        ]
                    }            
            },
            "size": 1000
        }


        response = conn.search(index=INDEX_EVENT_UNITS, body=query)

        for changes in response["hits"]["hits"]:
            description = changes["_source"].get("description")
            status = changes["_source"].get("current_status")
            timecode = changes["_source"].get("last_status_change")

            event_description = None
            if (status=="GETTING_READY"):
                event_description = f"{description} is about to start"
            elif (status=="RUNNING"):
                event_description = f"{description} is running"
            elif (status=="FINISHED"):
                event_description = f"{description} has finished"
            elif (status=="SCHEDULED_BREAK"):
                event_description = f"scheduled break for {description}"
            if (event_description is not None):
                logger.info (f"[{timecode}] CURRENT STATUS {event_description}")
                events.append(event_description)



    return events


def add_videosession_id_to_docs(es, ids, videosession_id, index="frames"):

    actions = []
    for doc_id in ids:
        actions.append({
            "_op_type": "update",
            "_index": index,
            "_id": doc_id,
            "doc": {
                "videosession_id": videosession_id
            },
            "doc_as_upsert": True  # Creates the doc if it doesn't exist
        })

    # Use the bulk API to update all documents
    helpers.bulk(es, actions)
    logger.debug(f"Updated {len(ids)} docs for {index} with videosession_id='{videosession_id}'")


def store_raw_news(connection, videosession_id, parameters, result, timecode):
   
    try:
       
        timestamp = timecode.strftime('%Y%m%d%H%M%S%f')
        # Check if the index exists, create if it doesn't
        if not connection.indices.exists(index=INDEX_RAW_NEWS):
            connection.indices.create(index=INDEX_RAW_NEWS)
            logger.info(f"Index '{INDEX_RAW_NEWS}' created.")

        # Update the document with the new history
        connection.index(
            index=INDEX_RAW_NEWS,
            id=timestamp,
            document={
                "timecode": timecode.isoformat(),
                "videosession_id": videosession_id,
                "parameters": parameters,
                "result": result,
                "created_on": datetime.now().isoformat()
            }
        )

    except ConnectionError:
        logger.error(f"Failed to connect to Elasticsearch. Please check the configuration.")
    except NotFoundError:
        logger.error(f"Index '{INDEX_RAW_NEWS}' not found and could not be created.")
        logger.info(f"Index '{INDEX_RAW_NEWS}' not found and could not be created.")
    except Exception as e:
        logger.error(f"Error store_raw_news: {str(e)}")

def get_vs_event_status(conn,videosession_id, start_time, end_time):
    
    events = []
    last_timecode = start_time.replace(tzinfo=ZoneInfo(TIMEZONE))

    try:

        videosession = conn.get(index=INDEX_VIDEOSESSIONS, id=videosession_id)

        query = {
            "query": {
                "bool": {
                        "must": [
                            {"terms": {"_id": videosession['_source']['sport_content']}},
                            {"range": {"last_status_change": {"gt": start_time, "lte": end_time}}},
                        ]
                    }            
            },
            "size": 1000
        }
        response = conn.search(index=INDEX_EVENT_UNITS, body=query)

        for changes in response["hits"]["hits"]:
            rsc = changes['_id']
            description = changes["_source"].get("description")
            status = changes["_source"].get("current_status")
            timecode = datetime.fromisoformat(changes["_source"].get("last_status_change")).replace(tzinfo=ZoneInfo(TIMEZONE))

            event_description = None
            if (status=="GETTING_READY"):
                event_description = f"{description} is about to start"
            elif (status=="RUNNING"):
                event_description = f"{description} has started"
            elif (status=="FINISHED"):
                event_description = f"{description} has finished"
            elif (status=="SCHEDULED_BREAK"):
                event_description = f"scheduled break for {description}"
            elif (status=="DELAYED"):
                event_description = f"{description} has been delayed"
            elif (status=="INTERRUPTED"):
                event_description = f"{description} has been interrupted"            

            if (event_description is not None):
                logger.info (f"[{timecode}] STATUS CHANGE {event_description}")
                events.append(event_description)

            if (last_timecode < timecode):
                last_timecode = timecode

        return last_timecode, events    
    
    except Exception as e:
        logger.error(f"Error in get_vs_event_status: {str(e)}")

    return last_timecode, events

def get_framedescription(conn, stream_id, start_time, end_time):

    last_timecode = start_time.replace(tzinfo=ZoneInfo(TIMEZONE))
    events = []
    frames_ids = []

    try:
        index_name=INDEX_FRAMES

        # Elasticsearch query
        query = {
            "query": {
                "bool": {
                    "must": [
                        {"term": {"stream_id.keyword": stream_id}},  # Check if session_id is in the videosessions array
                        {"range": {"timecode": {"gt": start_time, "lte": end_time}}},
                       # {"exists": {"field": "vl_text"}}  # Ensure vl_text exists We remove this to skip the ones that were not ready at real-time
                    ]
                }
            },
            "sort": [
                {"timecode": {"order": "asc"}}  # Sort by timecode in ascending order
            ],
            "size": 1000
            }
        # Execute the search query
        response = conn.search(index=index_name, body=query)

        # Extract and return documents with id, videosessions, and timecode
        frames = [
            {
                "id": hit["_id"],
                "timecode": hit["_source"].get("timecode"),
                "text": hit["_source"].get("vl_text", "")
            }
            for hit in response["hits"]["hits"]
        ]

        last_timecode = start_time.replace(tzinfo=ZoneInfo(TIMEZONE))
        events = []
        camera_cuts = []

        for frame in frames:
            if (frame['text']!=""):
                event_description = f"Description of the frame at {frame['timecode']}:\n {frame['text']}\n"
                events.append(event_description)
                logger.info (event_description)
            else:
                logger.warning (f"Frame at {frame['timecode']} not ready. SKIPPED!")

            camera_cuts.append(frame['timecode'])
            frames_ids.append(frame['id'])

            timecode = datetime.fromisoformat(frame['timecode']).replace(tzinfo=ZoneInfo(TIMEZONE))
            if (last_timecode < timecode):
                last_timecode = timecode                

        return last_timecode, events, frames_ids, camera_cuts
    
    except Exception as e:
        logger.error(f"Error in get_framedescription: {str(e)}")

    return last_timecode, events, frames_ids,[]

def get_transcriptions(conn, stream_id, start_time, end_time):
      
    last_timecode = start_time.replace(tzinfo=ZoneInfo(TIMEZONE))
    events = []
    transcription_ids = []

    try:

        index_name=INDEX_TRANSCRIPTIONS

        # Elasticsearch query
        query = {
            "query": {
                "bool": {
                    "must": [
                        {"term": {"stream_id.keyword": stream_id}},  # Check if session_id is in the videosessions array
                        {"range": {"timecode": {"gt": start_time, "lte": end_time}}}
                    ]
                }
            },
            "sort": [
                {"timecode": {"order": "asc"}}  # Sort by timecode in ascending order
            ],
            "size": 1000
            }
        
        # Execute the search query
        response = conn.search(index=index_name, body=query)

        # Extract and return documents with id, videosessions, and timecode
        transcriptions = [
            {
                "id": hit["_id"],
                "timecode": hit["_source"].get("timecode"),
                "text": hit["_source"].get("text")
            }
            for hit in response["hits"]["hits"]
        ]

        last_timecode = start_time.replace(tzinfo=ZoneInfo(TIMEZONE))
        events = []

        for transcription in transcriptions:
            
            event_description = f"{transcription['text']}\n"
            events.append(event_description)
            logger.info (f"[{transcription['timecode']}] TRANSCRIPTION  {transcription['text']}")
            timecode = datetime.fromisoformat(transcription['timecode']).replace(tzinfo=ZoneInfo(TIMEZONE))
            transcription_ids.append(transcription['id'])

            if (last_timecode < timecode):
                last_timecode = timecode

        return last_timecode, events, transcription_ids

    except Exception as e:
        logger.error(f"Error in get_transcriptions: {str(e)}")

    return last_timecode, events, transcription_ids


def get_startlist(conn, videosession_id) -> list:
    """
    Retrieve the startlist of participants for a given videosession.

    Args:
        conn: Elasticsearch connection object.
        videosession_id: The ID of the videosession.

    Returns:
        List of formatted participant event descriptions.
    """
    events = []
    try:
        videosession = conn.get(index=INDEX_VIDEOSESSIONS, id=videosession_id)
        sport_content_ids = videosession['_source'].get('sport_content', [])
        if not sport_content_ids:
            return events

        query = {
            "query": {
                "bool": {
                    "must": [
                        {"terms": {"_id": sport_content_ids}}
                    ]
                }
            }
        }

        response = conn.search(index=INDEX_EVENT_UNITS, body=query)
        for hit in response.get("hits", {}).get("hits", []):
            startlist = hit.get('_source', {}).get("startlist", [])
            for participant in startlist or []:
                participant_code = participant.get("participant_code", "")
                bib = participant.get("bib", "")
                organisation = participant.get("org", "")
                given_name = participant.get("given_name", "")
                family_name = participant.get("family_name", "")
                if given_name:
                    event_description = (
                        f"Code:{participant_code}, Bib:{bib} Name:{given_name} {family_name}, Country Code:{organisation}"
                    )
                    events.append(event_description)
        return events
    except Exception as e:
        logger.error(f"Error in get_startlist: {str(e)}")
        return events

def update_timecodes(conn, last, videosession_id, last_timecodes):

    logger.debug (f"updating last timecodes to {last} and {last_timecodes}")
    INDEX_NAME = INDEX_VIDEOSESSIONS
    # Update the document with the new history
    conn.update(
        index=INDEX_NAME,
        id=videosession_id,
        body={
            "doc": {
                "last_processed_timecode": last,
                "last_timecodes": last_timecodes
            }
        }
    )


def process_stream():
    conn = connect_to_db()
    INDEX_NAME = INDEX_VIDEOSESSIONS
    query = {
        "query": {
            "bool": {
                "filter": [              
                    { "term": { "status.keyword": "ON" } },
                    { "term": { "channel.keyword": STREAM_ID } },
                    { "term": { "type.keyword":   "VS" } }  
                ]
            }
        }
    }

    running_vs_in_stream = conn.search(index=INDEX_NAME, body=query)
    news_end_time = datetime.now(ZoneInfo(TIMEZONE)) - timedelta(seconds=SEGMENT_PROCESSING_DELAY)
    news_start_time = news_end_time - timedelta(seconds=SEGMENT_DURATION)
    start = time.time()

    for videosession in running_vs_in_stream["hits"]["hits"]:

        videosession_id = videosession['_id']
        stream_id = videosession['_source']['channel'] # We assume that stream_id will be the channel
        
        # Use setdefault for cleaner initialization
        src = videosession['_source']
        src.setdefault('last_processed_timecode', str(datetime.min) + ".000000")
       
        # Initialize last_timecodes dict if missing
        last_timecodes_by_input = src.setdefault('last_timecodes', {})

        # Use setdefault for each timecode type
        for key in ("timecode_status", "timecode_transcriptions", "timecode_frames"):
            last_timecodes_by_input.setdefault(key, MIN_DATETIME)

        logger.info(f"Videosession: {videosession_id} ({stream_id}). [{news_start_time} --> {news_end_time}]") 

        events_status, events_transcriptions, events_frames, camera_cuts = get_new_events(conn, videosession_id, stream_id, news_start_time, news_end_time, last_timecodes_by_input)
        
        if (len(events_status)>0 or len(events_transcriptions)>0 or len(events_frames)>0 ):
            get_summary(conn, news_start_time, news_end_time, videosession, videosession_id, stream_id,  events_status, events_transcriptions, events_frames, camera_cuts)

        update_timecodes(conn, news_end_time,videosession_id, last_timecodes_by_input)
        news_start_time = news_end_time
    
    end = time.time()
    # processing time
    elapsed_seconds = end - start
    adjusted_seconds = max(0, SEGMENT_DURATION - elapsed_seconds)
    logger.info(f"Waiting: {adjusted_seconds} secs") 
    time.sleep(adjusted_seconds)

def get_new_events(
    conn: Any,
    videosession_id: str,
    stream_id: str,
    start_time,
    end_time,
    last_timecodes_by_input: Dict[str, str]
) -> Tuple[List[str], List[str], List[str], List[str]]:
    """
    Fetches current status, transcriptions, and frame events since the last known timecodes.
    Updates last_timecodes_by_input in-place with the latest timecodes.

    Args:
        conn: Database/Elasticsearch connection object.
        videosession_id: The ID of the current video session.
        stream_id: The stream/channel ID.
        start_time:
        end_time:
        last_timecodes_by_input: Dict with keys 'timecode_status', 'timecode_transcriptions', 'timecode_frames'.

    Returns:
        Tuple of (events_status, events_transcriptions, events_frames, camera_cuts)
    """
    timecode, events_status = get_vs_event_status(conn, videosession_id, start_time, end_time)
    last_timecodes_by_input["timecode_status"] = str(timecode)

    timecode, events_transcriptions , transcriptions_ids= get_transcriptions(conn, stream_id, start_time, end_time)
    last_timecodes_by_input["timecode_transcriptions"] = str(timecode)
    add_videosession_id_to_docs(conn, transcriptions_ids, videosession_id, INDEX_TRANSCRIPTIONS )

    timecode, events_frames, frames_ids, camera_cuts = get_framedescription(conn, stream_id, start_time, end_time)
    last_timecodes_by_input["timecode_frames"] = str(timecode)
    add_videosession_id_to_docs(conn,frames_ids,videosession_id, INDEX_FRAMES )
        
    return events_status, events_transcriptions, events_frames, camera_cuts

def get_summary(conn, news_start_time, news_end_time, videosession, videosession_id, stream_id,  events_status, events_transcriptions, events_frames, camera_cuts):

    startlist = get_startlist(conn, videosession_id)
    current_events = get_vs_current_events(conn, videosession_id)

    # --- prepare parameters for llm

    if (len(events_transcriptions)==0):
        events_transcriptions.append("None")

    if (len(events_frames)==0):
        events_frames.append("None")                

    if (len(results)==0):
        context = "No context yet"
    else:
        context =  "\n".join(f"""{item_elem["summary"]}""" for item_elem in results[-1:])             

    start_time = time.time()
    logger.info ("Creating news...")

    
    parameters = {
        "timecode": news_start_time,
        "start_list":  "\n".join(startlist) if len(startlist) > 0 and (len(events_status)>0 or len(current_events)>0) else "", 
        "competition_events": "\n".join(events_status) if (len(events_status)>0) else "None", 
        "transcription":  "\n".join(events_transcriptions), 
        "frame_description": "\n".join(events_frames),  
        "context": context,
        "current_events": "\n".join(current_events) if (len(current_events)>0) else "No running events", 
        }
    
    result = conversation.invoke(parameters)
    results.append(result)

    print (f"------------------------------------------------------------------------")
    print (f"""{result["timecode"]}""")
    print (f"""{result["competition"]}""")
    print (f"""{result["title"]}""")            
    print (f"""{result["summary"]}""")
    print (f"""{result["relevance"]}""")
    print (f"""{result["changes"]}""")
    print (f"------------------------------------------------------------------------")

    # Stop the timer
    end_time = time.time()
    # Calculate and logger.info the elapsed time
    execution_time = end_time - start_time
    logger.info(f"Took {execution_time:.6f} seconds")

    # Adding more metadata

    result["stream_id"] = stream_id
    result["videosession_id"] = videosession_id
    result["videosession_title"] = videosession['_source']['title']
    result["status"] = "finished"
    result["timecode"] = news_start_time.isoformat() 
    result["timecode_out"] = news_end_time.isoformat()    
    result['camera_cuts']= camera_cuts

    if (result["changes"]!="no"):
        store_vector(result)
            
    store_raw_news(conn, videosession_id, parameters, result, news_start_time)


def store_vector(data):

    try:

        if (data['timecode']!=MIN_DATETIME):
            current_time = datetime.fromisoformat(data['timecode']).replace(tzinfo=ZoneInfo(TIMEZONE))
        else:
            current_time = datetime.fromisoformat(MIN_DATETIME).replace(tzinfo=ZoneInfo(TIMEZONE))

        timestamp = current_time.strftime('%Y%m%d%H%M%S%f')
        timecode = current_time.strftime('%Y-%m-%d %H:%M:%S')
        timestamp_int = int(round(current_time.timestamp()))

        header = f"[Video Session {data['videosession_id']}: {data['videosession_title']} | {data['competition']} | Timecode: {timecode} ] "
        text = header + data['summary']

        logger.debug(f"Storing vector embbedings: {data['timecode']}")

        doc = Document(
            id = timestamp,
            page_content=text, 
            metadata={
                'timecode': data['timecode'],
                'timecode_out': data['timecode_out'],
                'stream_id': data['stream_id'],
                'videosession_id': data['videosession_id'],
                'videosession_title': data['videosession_title'],
                'title': data['title'],
                'camera_cuts': data['camera_cuts'],
                'competition': data['competition'],
                'relevance': data['relevance'],
                'timestamp': timestamp_int,
                'summary': data['summary']
                })
        
        elastic_vector_search.add_documents(documents=[doc])

    except Exception as e:
        logger.error(f"Error in store_vector: {str(e)}")

if __name__ == '__main__':
    
    logger.info(f"Starting event_processor for {STREAM_ID}")
   

    while (True):
        
        try:
            process_stream()
        except Exception as e:
            logger.fatal(f"Fatal error in event_processor: {str(e)}")
            time.sleep(10)

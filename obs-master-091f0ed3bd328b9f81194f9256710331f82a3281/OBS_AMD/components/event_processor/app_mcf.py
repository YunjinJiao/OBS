from sqlalchemy import create_engine, Column, Integer, String
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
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
from langchain.tools import tool
from langchain import hub
from langchain_community.utilities.openapi import OpenAPISpec
from langchain.chains import LLMChain
from langchain_community.agent_toolkits.load_tools import load_tools
from langchain.agents import AgentExecutor, create_structured_chat_agent, create_json_chat_agent
from langchain.chains.conversation.memory import ConversationBufferMemory
from langchain_core.output_parsers import JsonOutputParser
import redis
from elasticsearch import Elasticsearch
from elasticsearch.exceptions import ConnectionError, NotFoundError
from pprint import pprint
from zoneinfo import ZoneInfo
from langchain_core.documents import Document
from elasticsearch import helpers
import sys

# Load environment variables from .env
load_dotenv(find_dotenv())
os.system('color')
# ElasticSearch credentials
ELASTICSEARCH_HOST = os.getenv('ELASTICSEARCH_HOST')
ELASTICSEARCH_USER = os.getenv('ELASTICSEARCH_USER')
ELASTICSEARCH_PASSWORD = os.getenv('ELASTICSEARCH_PASSWORD')
TIMEZONE = os.getenv('TIMEZONE')
STREAM_ID = os.getenv('STREAM_ID')
USE_LOCALTIME = os.getenv('BDF_USE_CURRENT_TIME_AS_TIMECODE') == "True"
REDIS_HOST = os.getenv('REDIS_HOST')
REDIS_PORT = os.getenv('REDIS_PORT') 
REDIS_PASSWORD = os.getenv('REDIS_PASSWORD')

# Indexes
INDEX_FRAMES = os.getenv('INDEX_FRAMES')
INDEX_VIDEOSESSIONS = os.getenv('INDEX_VIDEOSESSIONS')
INDEX_EVENT_UNITS = os.getenv('INDEX_EVENT_UNITS')
INDEX_NEWS = os.getenv('INDEX_NEWS')
INDEX_TRANSCRIPTIONS = os.getenv('INDEX_TRANSCRIPTIONS')
INDEX_VIDEOLOGS = os.getenv('INDEX_VIDEOLOGS')

date_format = "%Y-%m-%d %H:%M:%S.%f"
session_id = str(uuid.uuid4())
min_datetime = "1990-01-01T01:00:00Z"
max_datetime = "2100-01-01T01:00:00Z"
results = []

ALIBABA_CLOUD_STUDIO_API_KEY =  os.getenv('ALIBABA_CLOUD_STUDIO_API_KEY')
ALIBABA_CLOUD_STUDIO_BASE_URL =  os.getenv('ALIBABA_CLOUD_STUDIO_BASE_URL')
ALIBABA_CLOUD_STUDIO_LLM_MODEL =  os.getenv('ALIBABA_CLOUD_STUDIO_LLM_MODEL')

OFFAIR_MARGIN_MINUTES = 60

llm = ChatOpenAI(
    api_key=ALIBABA_CLOUD_STUDIO_API_KEY, 
    base_url=ALIBABA_CLOUD_STUDIO_BASE_URL, 
    model=ALIBABA_CLOUD_STUDIO_LLM_MODEL
    )

prompt = hub.pull("vldb_keywords_1")
conversation = (prompt | llm  | JsonOutputParser()).with_config({"tags": [ALIBABA_CLOUD_STUDIO_LLM_MODEL]})

# Connect to Redis with authentication
redis_client = redis.StrictRedis(
    host=REDIS_HOST,
    port=REDIS_PORT,
    password=REDIS_PASSWORD,
    decode_responses=True
)

class EventType(Enum):
    RESULT_STATUS_CHANGE = 1
    VIDEOLOG = 2
    TRANSCRIPTION = 3
    FRAME_DESCRIPTION = 4

def datetime_encoder(obj):
    if isinstance(obj, datetime):
        return obj.strftime("%Y-%m-%d %H:%M:%S.%f")
    raise TypeError("Type not serializable")

# Database connection function
def connect_to_db():
    conn = Elasticsearch([ELASTICSEARCH_HOST],basic_auth=(ELASTICSEARCH_USER, ELASTICSEARCH_PASSWORD))
    return conn

participants_dict = []



def get_vs_current_events(conn, videosession_id):
    
    videosession = conn.get(index=INDEX_VIDEOSESSIONS, id=videosession_id)
    events = []

    if ("sport_content" in videosession['_source']):
        query = {
            "query": {
                "bool": {
                        "filter": [
                            {"terms": {"_id": videosession['_source']['sport_content']}},
                            {"terms": {"current_status.keyword": ["RUNNING", "GETTING_READY","SCHEDULED_BREAK"]}}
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
                print (f"[{timecode}] CURRENT STATUS {event_description}")
                events.append(event_description)

        if (len(events)==0):
            events.append("No running events")

    return  events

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
    print(f"Updated {len(ids)} docs for {index} with videosession_id='{videosession_id}'")


def get_vs_event_status(conn, last_processed_timecode, videosession_id):
    
    events = []
    last_timecode = last_processed_timecode.replace(tzinfo=ZoneInfo(TIMEZONE))

    if (videosession_id is None):
        return last_timecode, events

    try:

        videosession = conn.get(index=INDEX_VIDEOSESSIONS, id=videosession_id)

        query = {
            "query": {
                "bool": {
                        "must": [
                            {"terms": {"_id": videosession['_source']['sport_content']}},
                            {"range": {"last_status_change": {"gt": last_processed_timecode}}}  # Filter timecode > current time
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
                print (f"[{timecode}] STATUS CHANGE {event_description}")
                events.append(event_description)

            if (last_timecode < timecode):
                last_timecode = timecode

        if (len(events)==0):
            events.append("No running events")

        return last_timecode, events    
    
    except Exception as e:
        print (f"Error: {str(e)}")

    return last_timecode, events

def get_next_framedescription(conn, last_processed_timecode, end_timecode, stream_id):

    events = []
    print (f"last processed timecode from {last_processed_timecode} to {end_timecode}")
    frames_ids = []

    try:
        index_name=INDEX_FRAMES

        # Elasticsearch query
        query = {
            "query": {
                "bool": {
                    "must": [
                        {"term": {"stream_id.keyword": stream_id}},  # Check if session_id is in the videosessions array
                        {"range": {"timecode": {"gt": last_processed_timecode.isoformat(timespec='milliseconds')}}},
                        {"range": {"timecode": {"lt": end_timecode.isoformat(timespec='milliseconds')}}},
                        {"exists": {"field": "vl_text"}}  # Ensure vl_text exists
                    ]
                }
            },
            "sort": [
                {"timecode": {"order": "asc"}}  # Sort by timecode in ascending order
            ],
            "size": 1
            }
        # Execute the search query
        response = conn.search(index=index_name, body=query)


        # Extract and return documents with id, videosessions, and timecode
        frames = [
            {
                "id": hit["_id"],
                "timecode": hit["_source"].get("timecode"),
                "text": hit["_source"].get("vl_text"),
                "oss_path": hit["_source"].get("oss_path")
            }
            for hit in response["hits"]["hits"]
        ]

        last_timecode = last_processed_timecode.replace(tzinfo=ZoneInfo(TIMEZONE))
        events = []
        oss_path = ""
        vl_text = ""
        frame_number = 1
        for frame in frames:
            
            event_description = f"{frame['text']}\n"
            oss_path = frame['oss_path']
            vl_text = frame['text']
            events.append(event_description)
            frames_ids.append(frame['id'])

            print (f"[{frame['timecode']}] FRAME  {frame['text']}")
            timecode = datetime.fromisoformat(frame['timecode']).replace(tzinfo=ZoneInfo(TIMEZONE))
            if (last_timecode < timecode):
                last_timecode = timecode
            frame_number = frame_number + 1

        return last_timecode, events, oss_path, vl_text, frames_ids
    
    except Exception as e:
        print (f"Error: {str(e)}")

    return last_timecode, events, "", ""


def get_startlist(conn, videosession_id):
          
    events = []

    if (videosession_id is None):
        return events
    
    try:
        videosession = conn.get(index=INDEX_VIDEOSESSIONS, id=videosession_id)

        # If there is one single event, we assume there will be one single startlist for the whole transmission
        if (True or len(videosession['_source']['sport_content'])==1):
            query = {
                "query": {
                    "bool": {
                        "must": [
                            {"terms": {"_id": videosession['_source']['sport_content']}}
                        ]
                    }
                }
            }
        else: # otherwise, we include only the running ones.
            query = {
                "query": {
                    "bool": {
                        "must": [
                            {"terms": {"_id": videosession['_source']['sport_content']}}
                        ],
                        "filter": [
                            {
                                "terms": {
                                    "current_status": ["GETTING_READY", "SCHEDULED_BREAK", "RUNNING"]
                                }
                            }
                        ]
                    }
                }
            }

        response = conn.search(index=INDEX_EVENT_UNITS, body=query)
     
        event_data = []

        for hit in response["hits"]["hits"]:
            startlist = hit['_source'].get("startlist")
            if startlist is not None:
                for participant in startlist:
                    participant_code = participant.get("participant_code", "")
                    bib = participant["bib"] if participant.get("bib", "") != "" else "N/A"
                    organisation = participant.get("org", "")
                    given_name = participant.get("given_name", "")
                    family_name = participant.get("family_name", "")
                    
                    if given_name != "":
                        event_description = f"Code:{participant_code}, Bib:{bib}, Name:{given_name} {family_name}, Country Code:{organisation}"
                        event_data.append((organisation, event_description))

        # Sort the collected data by organisation
        event_data.sort(key=lambda x: x[0])

        # Append sorted descriptions to the events list
        for _, description in event_data:
            events.append(description)

        return events    

    except Exception as e:
        print (f"Error: {str(e)}")

    return events

def update_last_processed_timecode(conn, last, videosession_id, last_timecodes):

    print (f"updating last timecodes to {last} and {last_timecodes}")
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


# --- 2. wrap the search in a tiny helper -------------------------------------
def search_videosession_by_title(conn, title: str):
    """
    Return up to `size` video‑session docs whose `title` matches `title`.
    """

    INDEX_NAME = INDEX_VIDEOSESSIONS

    body = {
        "query": {
            "bool": {
                # Full‑text match on the title
                "must": [
                    {
                        "match": {
                            "title": {
                                "query": title,
                                "operator": "and"
                            }
                        }
                    }
                ],
                # Exact filter on status (doesn’t affect _score)
                #"filter": [
                #    { "term": { "status.keyword": "ON" } }
                #],
                # Exclude any doc whose videofeed contains the substring “MCF”
                "must_not": [
                    { "wildcard": { "videofeed": "*MCF*" } }
                    # if videofeed is mapped as keyword use "videofeed.keyword"
                ]
            }
        }
    }

    try:
        resp = conn.search(index=INDEX_NAME, query=body["query"], size=1)
        hits = resp["hits"]["hits"]
        # Strip away the ES metadata and just return the _source docs
        if hits:
            # merge the document body with its ES _id so callers still get the id
            return hits[0]["_source"]["id"]
        return None

    except Exception as e:
        print("Search failed:", e)
    
    return None


def init():
    redis_client.ping()
    print("Connected to Redis")    

def publish_to_redis(stream_id, message):
    redis_client.publish(stream_id, json.dumps(message, default=str))
    print(f"Message published to channel {stream_id}")

def process_on_air_videosessions():
    # Connect to SQL Server
    conn = connect_to_db()

    INDEX_NAME = INDEX_VIDEOSESSIONS

    cutoff_time =  (datetime.now() - timedelta(minutes=OFFAIR_MARGIN_MINUTES)).replace(tzinfo=ZoneInfo(TIMEZONE)).isoformat()

    query = {
        "query": {
            "bool": {
                "should": [
                    {
                        "bool": {
                            "filter": [
                                { "term": { "status.keyword": "ON" } },
                                { "term": { "type.keyword": "MCF" } }
                            ]
                        }
                    },     
                    {
                        "bool": {
                            "filter": [
                                { "term": { "status.keyword": "OFF" } },
                                { "term": { "type.keyword": "MCF" } },
                                { "range": { "last_timecodes.timecode_frames.keyword": { "gt": cutoff_time } } }
                            ]
                        }
                    }
                ],
                "minimum_should_match": 1
            }
        }
    }

    print (query)

    running_videosessions = conn.search(index=INDEX_NAME, body=query)
    current_timecode = datetime.now()

    for videosession in running_videosessions["hits"]["hits"]:
        videosession_id = videosession['_id']
        videosession_title = videosession['_source']['title']
        print (f"Detected live mcf sessions: {videosession_id} {videosession_title}" )

    for videosession in running_videosessions["hits"]["hits"]:

        videosession_id = videosession['_id']
        videosession_title = videosession['_source']['title']
        parent_videosession_id = search_videosession_by_title(conn, videosession_title)

        print (f"Parent video session id: {parent_videosession_id}")

        stream_id = videosession['_source']['channel'] # We assume that stream_id will be the channel

        print (f"PROCESING {videosession_id} on {stream_id} ")

        if ("last_processed_timecode" not in videosession['_source']):
            videosession['_source']['last_processed_timecode'] = str(datetime.min)+ ".000000"

        last_processed_timecode = videosession['_source']['last_processed_timecode']

        if (last_processed_timecode=='0001-01-01 00:00:00.000000'):
            last_processed_timecode=min_datetime

        if ("last_timecodes" not in videosession['_source']):
            videosession['_source']['last_timecodes'] = {}

        last_timecodes = videosession['_source']['last_timecodes']

        if ("timecode_frames" not in last_timecodes):
            last_timecodes["timecode_frames"] = min_datetime            
        if ("timecode_end_frames" not in last_timecodes):
            last_timecodes["timecode_end_frames"] = max_datetime                    

        print(f"Indexing new events for MCF {videosession_id} since {last_timecodes} stream_id {stream_id} parent: {parent_videosession_id}") 

        previous_timecode =  datetime.fromisoformat(last_timecodes["timecode_frames"]).replace(tzinfo=ZoneInfo(TIMEZONE))
        frame_timecode_end = datetime.fromisoformat(last_timecodes["timecode_end_frames"]).replace(tzinfo=ZoneInfo(TIMEZONE))
        timecode, events_frames, oss_path, vl_text, frames_ids = get_next_framedescription(conn, previous_timecode, frame_timecode_end, stream_id)

        #we manage a end timecode for frames processing, this is for re-regenarion of certain videlogs, based on timecode and timecode_end.
        if (timecode>frame_timecode_end):
            print (f"frame at {timecode} skipped due to a limit in frame timecode end: {frame_timecode_end}")
            continue

        if (len(events_frames)==0):
            continue 

        last_timecodes["timecode_frames"] = str(timecode.isoformat())
        add_videosession_id_to_docs(conn,frames_ids,videosession_id, INDEX_FRAMES )
        

        startlist = get_startlist(conn, parent_videosession_id)
        current_events = get_vs_current_events(conn, parent_videosession_id)
        # print ("Startlist:")
        # print ("\n".join(startlist))
             

        if (len(results)==0):
            context = "No context yet"
        else:
            context =  "\n".join(f"{item_elem["keywords"]}\n" for item_elem in results[-1:])             

        start_time = time.time()
        print ("Calling LLM to summarize content...")
        result = conversation.invoke(
            {"timecode": timecode,
            "start list":  "\n".join(startlist), 
            "image": "\n".join(events_frames),  
            "previous information": context,
            "current running events": current_events              
            })
        
        print (result)
        results.append(result)

        print (f"------------------------------------------------------------------------")
        print (f"\033[90m{result["timecode"]}\033[0m")
        print (f"\033[93m{result["keywords"]}\033[0m")            
        print (f"\033[94m{result["participants"]}\033[0m")
        print (f"\033[90m-->{result["justification"]}\033[0m")
        # print (f"\033[94m{result["vips"]}\033[0m")
        print (f"\033[92m{result["relevance"]}\033[0m")
        print (f"\033[90m{result["changes"]}\033[0m")
        print (f"------------------------------------------------------------------------")

        # Stop the timer
        end_time = time.time()
        # Calculate and print the elapsed time
        execution_time = end_time - start_time
        print(f"Took {execution_time:.6f} seconds")

        result["stream_id"] = stream_id
        result["videosession_id"] = videosession_id
        result["parent_videosession_id"] = parent_videosession_id
        result["status"] = "finished"
        result["timecode"] = timecode.isoformat()
        result["oss_path"] = oss_path
        result["vl_text"] = vl_text
        result["last_update"] = current_timecode.isoformat()
        result["execution_time"] = execution_time

        #if (result["changes"]!="no"): # For now we process all 
        print(f"Storing message: {result['timecode']} : {result['keywords']} {result['participants']}")
        # Update the document with the new history
        timestamp = timecode.strftime('%Y%m%d%H%M%S%f')

        if (result["changes"]!="no"):
            conn.index(
                index=INDEX_VIDEOLOGS,
                id=timestamp,
                document=result
            )


        last_processed_timecode = current_timecode
        update_last_processed_timecode(conn, current_timecode,videosession_id, last_timecodes)

    time.sleep(10)
      
if __name__ == '__main__':
    
    init()
    print("Waiting for events...")

    if len(sys.argv)>1 and sys.argv[1]=="now":
        min_datetime = str(datetime.now().replace(tzinfo=ZoneInfo(TIMEZONE)).isoformat())
        print(f"Waiting for events from {min_datetime}...")
    elif len(sys.argv)>1:
        min_datetime = sys.argv[1]
        print(f"Waiting for events from {min_datetime}...")        
    else:
        print("Waiting for events...")        

    while (True):
        try:
            prompt = hub.pull("vldb_keywords_1")
            conversation = (prompt | llm  | JsonOutputParser()).with_config({"tags": [ALIBABA_CLOUD_STUDIO_LLM_MODEL]})
            process_on_air_videosessions()
        except Exception as e:
            print(str(e))
            
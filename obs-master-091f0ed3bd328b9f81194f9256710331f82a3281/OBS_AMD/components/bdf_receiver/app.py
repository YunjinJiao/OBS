from flask import Flask, request, jsonify
import xml.etree.ElementTree as ET
import os
from dotenv import load_dotenv,find_dotenv
from datetime import datetime, timedelta, timezone
import uuid
from zoneinfo import ZoneInfo
import threading
from elasticsearch import Elasticsearch
from elasticsearch.exceptions import ConnectionError, NotFoundError
import logging
from typing import Any, Dict, List, Tuple

# Configure logging
logging.basicConfig(
    level=logging.INFO,  # Set minimum log level
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)

logging.getLogger("httpx").setLevel(logging.CRITICAL)
logging.getLogger("urllib3").setLevel(logging.CRITICAL)
logging.getLogger("requests").setLevel(logging.CRITICAL)
logging.getLogger("elastic_transport").setLevel(logging.CRITICAL)

logger = logging.getLogger("bdf_receiver")


# Load environment variables from .env
if (os.getenv("USE_LOCAL_VARIABLES_ONLY")!="YES"):
    load_dotenv(find_dotenv())

logger.info("Starting bdf_receiver")

TIMEZONE = os.getenv('TIMEZONE')
USE_LOCALTIME = os.getenv('BDF_USE_CURRENT_TIME_AS_TIMECODE') == "True"
# Elasticsearch configuration
ELASTICSEARCH_HOST = os.getenv('ELASTICSEARCH_HOST')
ELASTICSEARCH_USER = os.getenv('ELASTICSEARCH_USER')
ELASTICSEARCH_PASSWORD = os.getenv('ELASTICSEARCH_PASSWORD')

# Indexes
INDEX_FRAMES = os.getenv('INDEX_FRAMES')
INDEX_VIDEOSESSIONS = os.getenv('INDEX_VIDEOSESSIONS')
INDEX_EVENT_UNITS = os.getenv('INDEX_EVENT_UNITS')
INDEX_NEWS = os.getenv('INDEX_NEWS')
INDEX_TRANSCRIPTIONS = os.getenv('INDEX_TRANSCRIPTIONS')
INDEX_VIDEOLOGS = os.getenv('INDEX_VIDEOLOGS')
INDEX_ARCHIVE_VIDEOLOGS = os.getenv('INDEX_ARCHIVE_VIDEOLOGS')

session_id = str(uuid.uuid4())
default_status = "Pending"
app = Flask(__name__)

logger.info(f"INDEX_FRAMES: '{INDEX_FRAMES}'")
logger.info(f"INDEX_VIDEOSESSIONS: '{INDEX_VIDEOSESSIONS}'")
logger.info(f"INDEX_EVENT_UNITS: '{INDEX_EVENT_UNITS}'")
logger.info(f"INDEX_NEWS: '{INDEX_NEWS}'")
logger.info(f"INDEX_TRANSCRIPTIONS: '{INDEX_TRANSCRIPTIONS}'")
logger.info(f"INDEX_VIDEOLOGS: '{INDEX_VIDEOLOGS}'")
logger.info(f"INDEX_ARCHIVE_VIDEOLOGS: '{INDEX_ARCHIVE_VIDEOLOGS}'")

# Database connection function
def connect_to_db():
    conn = Elasticsearch([ELASTICSEARCH_HOST],basic_auth=(ELASTICSEARCH_USER, ELASTICSEARCH_PASSWORD))
    return conn

# Function to insert keywords into the database
def insert_vs_to_db(connection, id, title, channel, bs_start, bs_end, videofeed, vstype, fops, eventname, action, type):

    """
    Insert a list of keywords into the 'videosessions' table.
    """
    INDEX_NAME = INDEX_VIDEOSESSIONS

    try:
        # Check if the index exists, create if it doesn't
        if not connection.indices.exists(index=INDEX_NAME):
            connection.indices.create(index=INDEX_NAME)
            logger.info(f"Index '{INDEX_NAME}' created.")

        # Document to insert/update
        document = {
            "id": id,
            "title": title,
            "channel": channel,
            "bs_start": bs_start,
            "bs_end": bs_end,
            "videofeed":videofeed,
            "vstype":vstype,
            "fops":fops,
            "eventname":eventname,
            "action":action,
            "type": type
        }

        # Insert or update document by Id
        response = connection.index(
            index=INDEX_NAME,
            id=document["id"],  # Use the Id field as the document ID
            body=document
        )

        logger.debug(f"Videosession: {id} {title}")

    except ConnectionError:
        logger.info("Failed to connect to Elasticsearch. Please check the configuration.")
    except Exception as e:
        logger.info(f"An error occurred: {e}")



# Function to insert keywords into the database
def insert_keywords_to_db(connection, id, session_id, creation_date, status, timecode, rsc, keywords, participants, people, videosessions, level, freetext, logsheet, discipline, event, phase, unit,periodofplay, longdescription, match):

    """
    Insert a list of keywords into the 'videologs' table.
    """
    INDEX_NAME = INDEX_ARCHIVE_VIDEOLOGS

    try:
        # Check if the index exists, create if it doesn't
        if not connection.indices.exists(index=INDEX_NAME):
            connection.indices.create(index=INDEX_NAME)
            logger.info(f"Index '{INDEX_NAME}' created.")

        for first_id in videosessions:
            logger.info(f"Adding to {first_id}")
            document = {
                "id": id,
                "session_id": session_id,
                "creation_date": creation_date,
                "logsheet": logsheet,
                "status": status,
                "timecode": timecode,
                "videosession_id":first_id,
                "rsc":rsc,
                "discipline":discipline,
                "event":event,
                "phase":phase,
                "unit":unit,
                "periodofplay":periodofplay,
                "match":match,
                "match":longdescription,
                "keywords":keywords,
                "participants":participants,
                "people":people,
                "videosessions":videosessions,
                "level": level,
                "freetext": freetext
            }

            # Insert or update document by Id
            response = connection.index(
                index=INDEX_NAME,
                id=document["id"]+"_" + first_id,  # Use the Id field as the document ID
                body=document
            )




    except ConnectionError:
        logger.info("Failed to connect to Elasticsearch. Please check the configuration.")
    except Exception as e:
        logger.info(f"An error occurred: {e}")


# Function to insert keywords into the database
def delete_videolog_db(connection, id):
    
    INDEX_NAME = INDEX_ARCHIVE_VIDEOLOGS

    try:
        # Delete document by ID
        response = connection.delete(index=INDEX_NAME, id=id)
        logger.info(f"Document with ID {id} deleted successfully:", response)

    except ConnectionError:
        logger.info("Failed to connect to Elasticsearch. Please check the configuration.")
    except Exception as e:
        logger.info(f"An error occurred: {e}")

def process_obs_bdf_vid_log(xml_tree):
    """
    Process XML for DocumentType 'OBS_BDF_VID_LOG'.
    Extracts 'Keyword' elements and stores them in the database.
    """
    root = xml_tree.getroot()
    id = xml_tree.find(".//LogId").text
    action = xml_tree.find(".//Action").text
    connection = connect_to_db()

    if (action=="DELETE"):
        
        delete_videolog_db(connection, id)

    else:

        creation_date = datetime.now(tz=timezone.utc)

        if (USE_LOCALTIME):
            timecode = datetime.now(ZoneInfo(TIMEZONE))
        else: 
            date_string = root.attrib.get("Date") + " " + root.attrib.get("Time")[0:6]
            date_format = "%Y-%m-%d %H%M%S"
            timecode =  datetime.strptime(date_string, date_format).replace(tzinfo=ZoneInfo(TIMEZONE))

        level = xml_tree.find(".//Level").text
        freetext = xml_tree.find(".//FreeText").text
        rsc = xml_tree.find(".//RSC").text

        discipline = xml_tree.find(".//Discipline").text
        event = xml_tree.find(".//Event").text
        phase = xml_tree.find(".//Phase").text
        unit = xml_tree.find(".//Unit").text
        periodofplay = xml_tree.find(".//PeriodOfPlay").text
        longdescription = xml_tree.find(".//LongDescription").text
        match = xml_tree.find(".//Match").text

        logsheet = xml_tree.find(".//LogSheetName").text
        keywords = [keyword_elem.text for keyword_elem in xml_tree.findall(".//Keyword") if keyword_elem.text]
        participants  = [partic_elem.text for partic_elem in xml_tree.findall(".//GenericInfo") if partic_elem.text]
        people  = [partic_elem.text for partic_elem in xml_tree.findall(".//Person") if partic_elem.text]
        videosessions = root.attrib.get("BDFVideoSessionId").split(';')
        insert_keywords_to_db(connection, id, session_id,creation_date,default_status, timecode, rsc,keywords, participants,people,videosessions, level, freetext, logsheet, discipline, event, phase, unit,periodofplay, longdescription, match  )
        

# Function to insert keywords into the database
# TO BE IMPLEMENTED IF NEEDED
def insert_participant_to_db(connection, participant_code,status,GivenName,FamilyName,TVName,Organisation,MainFunction):

    """
    Insert a list of keywords into the 'participants' table.
    """
    INDEX_NAME = "participants"

    try:
        # Check if the index exists, create if it doesn't
        if not connection.indices.exists(index=INDEX_NAME):
            connection.indices.create(index=INDEX_NAME)
            logger.info(f"Index '{INDEX_NAME}' created.")

        # Document to insert/update
        document = {
            "id": participant_code,
            "status": status,
            "given_name": GivenName,
            "family_Name": FamilyName,
            "tv_name": TVName,
            "organisation":Organisation,
            "main_function":MainFunction
        }

        # Insert or update document by Id
        response = connection.index(
            index=INDEX_NAME,
            id=document["id"],  # Use the Id field as the document ID
            body=document
        )

    except ConnectionError:
        logger.info("Failed to connect to Elasticsearch. Please check the configuration.")
    except Exception as e:
        logger.info(f"An error occurred: {e}")



# Function to insert keywords into the database
def change_vs_status(connection, id, status, timecode):

    """
    Insert a list of keywords into the 'videosessions' table.
    """

    INDEX_NAME = INDEX_VIDEOSESSIONS

    try:
        # Check if the index exists, create if it doesn't
        if not connection.indices.exists(index=INDEX_NAME):
            connection.indices.create(index=INDEX_NAME)
            logger.info(f"Index '{INDEX_NAME}' created.")

        if (status=="ON"):
            # Document to insert/update
            connection.update(
                index=INDEX_NAME,
                id=id,
                body={
                    "doc": {
                        "status": "ON",
                        "real_start": timecode
                    }
                }
            )
        else:
            # Document to insert/update
            connection.update(
                index=INDEX_NAME,
                id=id,
                body={
                    "doc": {
                        "status": "OFF",
                        "real_end": timecode
                    }
                }
            )

    except ConnectionError:
        logger.info("Failed to connect to Elasticsearch. Please check the configuration.")
    except Exception as e:
        logger.info(f"An error occurred: {e}")

    
def insert_sport_content_to_db(connection, id, items):

    """
    Insert a list of keywords into the 'sport_content' table.
    """

    INDEX_NAME = INDEX_VIDEOSESSIONS

    try:
        # Check if the index exists, create if it doesn't
        if not connection.indices.exists(index=INDEX_NAME):
            connection.indices.create(index=INDEX_NAME)
            logger.info(f"Index '{INDEX_NAME}' created.")

        logger.info (f"adding rsc to {id}")
        connection.update(
            index=INDEX_NAME,
            id=id,
            body={
                "doc": {
                    "sport_content": items
                }
            }
        )

    except ConnectionError:
        logger.info("Failed to connect to Elasticsearch. Please check the configuration.")
    except Exception as e:
        logger.info(f"An error occurred: {e}")

    

def insert_schedule_status_to_db(connection, creation_date, timecode, rsc, status, videosessions):

    """
    Insert a list of keywords into the 'event_status' table.
    """
    INDEX_NAME = INDEX_EVENT_UNITS

    try:
        # Check if the index exists, create if it doesn't
        if not connection.indices.exists(index=INDEX_NAME):
            connection.indices.create(index=INDEX_NAME)
            logger.info(f"Index '{INDEX_NAME}' created.")


        doc = connection.get(index=INDEX_NAME, id=rsc)

        # Extract current history and add the new entry
        current_history = doc['_source'].get('status_changes', [])
        current_history.append({'timecode': timecode, 'status': status, 'updated_on': creation_date})
   
        # Update the document with the new history
        connection.update(
            index=INDEX_NAME,
            id=rsc,
            body={
                "doc": {
                    "current_status": status,
                    "status_changes": current_history,
                    "last_status_change": timecode
                }
            }
        )

    except ConnectionError:
        logger.info("Failed to connect to Elasticsearch. Please check the configuration.")
    except Exception as e:
        logger.info(f"An error occurred: {e}")


def insert_event_unit(connection, rsc, description):

    """
    Insert a list of keywords into the 'event_units' table.
    """

    INDEX_NAME = INDEX_EVENT_UNITS

    try:
        # Check if the index exists, create if it doesn't
        if not connection.indices.exists(index=INDEX_NAME):
            connection.indices.create(index=INDEX_NAME)
            logger.info(f"Index '{INDEX_NAME}' created.")


        document = {
            "id": rsc,
            "description": description
        }

        logger.debug(f"Event Unit: {rsc} {description}")

        # Insert or update document by Id
        response = connection.index(
            index=INDEX_NAME,
            id=document["id"],  # Use the Id field as the document ID
            body=document
        )

    except ConnectionError:
        logger.info("Failed to connect to Elasticsearch. Please check the configuration.")
    except Exception as e:
        logger.info(f"An error occurred: {e}")
    

def insert_startlist(connection, rsc, partics):

    """
    Insert a list of keywords into the 'event_units' table.
    """
    INDEX_NAME = INDEX_EVENT_UNITS

    try:
        # Check if the index exists, create if it doesn't
        if not connection.indices.exists(index=INDEX_NAME):
            connection.indices.create(index=INDEX_NAME)
            logger.info(f"Index '{INDEX_NAME}' created.")


        # Update the document with the new history
        connection.update(
            index=INDEX_NAME,
            id=rsc,
            body={
                "doc": {
                    "startlist": partics
                }
            }
        )

    except ConnectionError:
        logger.info("Failed to connect to Elasticsearch. Please check the configuration.")
    except Exception as e:
        logger.info(f"An error occurred: {e}")



def TypeOfVs(VideoFeed):
    if ("MCF" in VideoFeed):
        return "MCF"
    else:
        return "VS"

def process_videosession(xml_tree):
    """
    Process XML for DocumentType 'OBS_BDF_SCH_ITVS_VIDEOSESSION*'.
    Extracts 'Keyword' elements and stores them in the database.
    """
    connection = connect_to_db()
   
    for videosession in xml_tree.findall(".//VideoSession"):

        
        id = videosession.find(".//Id").text
        action = videosession.find(".//Action").text
        logger.info (f"procesing videosession {id}")
        if (action=="DELETE"):
            # todo
            logger.info (f"Deleting vs {id}")
        else:
            creation_date = datetime.now(tz=timezone.utc)
            title = videosession.find(".//Title").text
            channel = videosession.find(".//Channel").text
            bs_start = videosession.find(".//BroadcastStartTime").text
            bs_end = videosession.find(".//BroadcastEndTime").text
            videofeed = videosession.find(".//VideoFeed").text
            vstype = videosession.find(".//Type").text
            type = TypeOfVs(videosession.find(".//VideoFeed").text)
            fops = [fop_elem.text for fop_elem in videosession.findall(".//FieldOfPlayCode") if fop_elem.text]
            eventname = videosession.find(".//EventSessionName").text
            action =  videosession.find(".//Action").text
            insert_vs_to_db(connection, id,title,channel,bs_start, bs_end, videofeed, vstype, '|'.join(fops), eventname, action, type)

    connection.close()           


def process_partic(xml_tree):
    """
    Process XML for DocumentType 'DT_PARTIC' or DT_PARTIC_UPDATE.
    Extracts 'Keyword' elements and stores them in the database.
    """

    connection = connect_to_db()

    for participant in xml_tree.findall(".//Participant"):
        code = participant.attrib.get("Code")
        status = participant.attrib.get("Status")
        creation_date = datetime.now(tz=timezone.utc)
        given_name = participant.attrib.get("GivenName")
        family_name = participant.attrib.get("FamilyName")
        tv_name = participant.attrib.get("TVName")
        org = participant.attrib.get("Organisation")
        mainfunction = participant.attrib.get("MainFunctionId")
        insert_participant_to_db(connection, code,status,given_name,family_name, tv_name,org, mainfunction)

def process_videosession_status(xml_tree):
    """
    Process XML for DocumentType 'or document_type == "OBS_BDF_SCH_ITVS_VS_STATUS_CHANGE'.
    """

    connection = connect_to_db()

    root = xml_tree.getroot()
    
    if (USE_LOCALTIME):
        timecode = datetime.now(ZoneInfo(TIMEZONE))
    else: 
        date_string = root.attrib.get("Date") + " " + root.attrib.get("Time")[0:6]
        date_format = "%Y-%m-%d %H%M%S"
        timecode =  datetime.strptime(date_string, date_format).replace(tzinfo=ZoneInfo(TIMEZONE))


    id = root.attrib.get("BDFVideoSessionId")
    status = xml_tree.find(".//Status").text
    change_vs_status(connection, id, status, timecode)
            

def process_event_status(xml_tree):

    """
    Process XML for document_type == "DT_SCHEDULE_UPDATE'.
    """
    connection = connect_to_db()

    root = xml_tree.getroot()
    creation_date = datetime.now(tz=timezone.utc)

    if (USE_LOCALTIME):
        timecode = datetime.now(ZoneInfo(TIMEZONE))
    else: 
        date_string = root.attrib.get("Date") + " " + root.attrib.get("Time")[0:6]
        date_format = "%Y-%m-%d %H%M%S"
        timecode =  datetime.strptime(date_string, date_format).replace(tzinfo=ZoneInfo(TIMEZONE))

    videosessions = root.attrib.get("BDFVideoSessionId").split(';')
    for event_unit in xml_tree.findall(".//Unit"):
        code = event_unit.attrib.get("Code")
        status = event_unit.attrib.get("ScheduleStatus")
        startlist = event_unit.findall(".//Athlete")
        insert_schedule_status_to_db(connection, creation_date, timecode, code, status, videosessions )

def process_startlist(xml_tree):

    root = xml_tree.getroot()
    code = root.attrib.get("DocumentCode")

    connection = connect_to_db()
    partics=[]

    for result in xml_tree.findall(".//Result"):
        startlist = result.findall(".//Athlete")
        for partic in startlist:

            if partic.find(".//Description") is not None:
                partic_code = partic.attrib.get("Code")

                if (partic.find(".//Description") is not None):
                    org = partic.find(".//Description").attrib.get("Organisation")
                else:
                    org = "" 

                if (partic.attrib.get("Bib") is not None):
                    bib = partic.attrib.get("Bib")
                else:
                    bib = "" 

                if (partic.find(".//Description") is not None):
                    family_name = partic.find(".//Description").attrib.get("FamilyName")
                else:
                    family_name = "" 

                if (partic.find(".//Description") is not None):
                    given_name = partic.find(".//Description").attrib.get("GivenName")
                else:
                    given_name = ""                         

            partics.append({'participant_code': partic_code, 'org': org, 'bib': bib, 'family_name': family_name, 'given_name': given_name })
        
            logger.info (f"Number:{bib} Name: {given_name} {family_name} ({org})")
        
    if (partic_code is not None):
        insert_startlist(connection, code, partics)


def process_live_result(xml_tree):

    root = xml_tree.getroot()
    code = root.attrib.get("DocumentCode")
    comp_code = root.attrib.get("CompetitionCode")


def process_sport_content(xml_tree):
    """
    Process XML for DocumentType 'or document_type == "OBS_BDF_SPORT_CONTENT'.
    """
    connection = connect_to_db()
    for videosession in xml_tree.findall(".//VsContent"):
        id = videosession.find(".//VideoSessionId").text
        rscs = [rsc_elem.text for rsc_elem in videosession.findall(".//Item/RSC") if rsc_elem.text]
        insert_sport_content_to_db(connection, id,rscs)

def process_dt_codes_event_unit(xml_tree):
    """
    Process XML for DocumentType 'or document_type == "DT_CODES' for Event Units.
    """
    connection = connect_to_db()
    for codeset in xml_tree.findall(".//CodeSet"):
        code = codeset.attrib.get("Code")
        description = codeset.find(".//Language[@Language='ENG']").attrib.get("LongDescription")
        insert_event_unit(connection, code, description)   

@app.route('/upload', methods=['POST'])
def upload_files():
    """
    Handles the upload of multiple XML files via HTTP POST request.
    """
    try:
        xml_tree = ET.ElementTree(ET.fromstring(request.data))
        root = xml_tree.getroot()

        # Extract the DocumentType attribute from the OdfBody element
        document_type = root.attrib.get("DocumentType")
        document_subtype = root.attrib.get("DocumentSubtype")
        document_resultstatus = root.attrib.get("ResultStatus")

        logger.info("Received %s - %s - %s", document_type, document_subtype, document_resultstatus)

        # Route the processing based on DocumentType
        if document_type == "OBS_BDF_SCH_ITVS_VIDEOSESSION_UPDATE" or document_type == "OBS_BDF_SCH_ITVS_VIDEOSESSION_FULL":
            thread = threading.Thread(target=process_videosession, args=(xml_tree,))
            thread.start()      
        elif document_type == "OBS_BDF_SCH_ITVS_VS_STATUS_CHANGE":
            thread = threading.Thread(target=process_videosession_status, args=(xml_tree,))
            thread.start()                
        elif document_type == "OBS_BDF_SCH_SPORT_CONTENT":
            thread = threading.Thread(target=process_sport_content, args=(xml_tree,))
            thread.start()   
        elif document_type == "DT_CODES" and document_subtype == "EVENT_UNIT":
            thread = threading.Thread(target=process_dt_codes_event_unit, args=(xml_tree,))
            thread.start()               
        elif document_type == "DT_SCHEDULE_UPDATE":
            thread = threading.Thread(target=process_event_status, args=(xml_tree,))
            thread.start()               
        elif document_type == "DT_RESULT" and document_resultstatus == "START_LIST":
            thread = threading.Thread(target=process_startlist, args=(xml_tree,))
            thread.start()       
        elif document_type == "DT_PARTIC" or document_type == "DT_PARTIC_UPDATE":
            thread = threading.Thread(target=process_partic, args=(xml_tree,))
            thread.start()              
        if document_type == "OBS_BDF_VID_LOG":
            thread = threading.Thread(target=process_obs_bdf_vid_log, args=(xml_tree,))
            thread.start()
        else:
            return jsonify({"error": f"Unsupported DocumentType: {document_type}"}), 200

    except ET.ParseError:
        logger.info("Invalid XML Format")
        return jsonify({"error": "Invalid XML format"}), 400
    except Exception as e:
        logger.info(f"Error receiving message: {str(e)}")
        return jsonify({"error": str(e)}), 500
    
    logger.info(f"Succesfully processed ")
    return jsonify({"message": "Files processed successfully"}), 200

if __name__ == '__main__':

    logger.info (f"USE_LOCALTIME={USE_LOCALTIME}")
    app.run(debug=True)

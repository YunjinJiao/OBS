import cv2
import boto3
import uuid
import os
import sys
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv,find_dotenv
import time
from zoneinfo import ZoneInfo
from elasticsearch import Elasticsearch
from elasticsearch.exceptions import ConnectionError, NotFoundError

# Load environment variables from .env
load_dotenv(find_dotenv())

# Alibaba OSS credentials
ALIBABA_ACCESS_KEY_ID = os.getenv('ALIBABA_ACCESS_KEY_ID')
ALIBABA_ACCESS_KEY_SECRET = os.getenv('ALIBABA_ACCESS_KEY_SECRET')
ALIBABA_ENDPOINT = os.getenv('ALIBABA_ENDPOINT')
ALIBABA_BUCKET = os.getenv('ALIBABA_BUCKET')

# ElasticSearch credentials
ELASTICSEARCH_HOST = os.getenv('ELASTICSEARCH_HOST')
ELASTICSEARCH_USER = os.getenv('ELASTICSEARCH_USER')
ELASTICSEARCH_PASSWORD = os.getenv('ELASTICSEARCH_PASSWORD')

LOCAL_STORAGE_PATH = './uploads'  
PRECISION = 0.85 # from 0 to 1. Sensibiliy of the system to detect changes.
OFFSET = 40 # multiply by frame_interval
TIMEZONE = os.getenv('TIMEZONE')
STREAM_ID = os.getenv('STREAM_ID')
srt_url = os.getenv('STREAM_URL')

# Indexes
INDEX_FRAMES = os.getenv('INDEX_FRAMES')
INDEX_FRAMES_SESSIONS = os.getenv('INDEX_FRAMES_SESSIONS')
INDEX_VIDEOSESSIONS = os.getenv('INDEX_VIDEOSESSIONS')
INDEX_EVENT_UNITS = os.getenv('INDEX_EVENT_UNITS')
INDEX_NEWS = os.getenv('INDEX_NEWS')
INDEX_TRANSCRIPTIONS = os.getenv('INDEX_TRANSCRIPTIONS')
INDEX_VIDEOLOGS = os.getenv('INDEX_VIDEOLOGS')

# OSS client setup
oss_client = boto3.client(
    's3',
    aws_access_key_id=ALIBABA_ACCESS_KEY_ID,
    aws_secret_access_key=ALIBABA_ACCESS_KEY_SECRET,
    endpoint_url="https://" + ALIBABA_ENDPOINT
)

# Database connection function
def connect_to_db():
    conn = Elasticsearch([ELASTICSEARCH_HOST],basic_auth=(ELASTICSEARCH_USER, ELASTICSEARCH_PASSWORD))
    return conn

# Insert data into SQL Server
def insert_job_into_db(session_id, job_id, creation_date, status, oss_path, frame, timecode):

    connection = connect_to_db()

    INDEX_NAME = INDEX_FRAMES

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
            "status": status,
            "timecode": timecode,
            "oss_path":oss_path,
            "frame":frame,
            "stream_id": STREAM_ID,
            "context": ""
        }

        # Insert or update document by Id
        response = connection.index(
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


# Insert data into SQL Server
def insert_session(session_id, creation_date, oss_path):

    connection = connect_to_db()

    INDEX_NAME = INDEX_FRAMES_SESSIONS

    try:
        # Check if the index exists, create if it doesn't
        if not connection.indices.exists(index=INDEX_NAME):
            connection.indices.create(index=INDEX_NAME)
            print(f"Index '{INDEX_NAME}' created.")

        # Document to insert/update
        document = {
            "session_id": session_id,
            "creation_date": creation_date,
            "oss_path":oss_path,
            "stream_id": STREAM_ID,
        }

        # Insert or update document by Id
        response = connection.index(
            index=INDEX_NAME,
            body=document
        )

    except ConnectionError:
        print("Failed to connect to Elasticsearch. Please check the configuration.")
    except NotFoundError:
        print(f"Index '{INDEX_NAME}' not found and could not be created.")
    except Exception as e:
        print(f"An error occurred: {e}")


# Upload frame to Alibaba OSS
def upload_to_oss(file_path, oss_path):
    with open(file_path, "rb") as file:
        oss_client.upload_fileobj(file, ALIBABA_BUCKET, oss_path)
    return f"https://{ALIBABA_BUCKET}.{ALIBABA_ENDPOINT}/{oss_path}"

# Extract frames from video
def extract_frames(video_path, session_id):

    # Ensure the local download directory exists
    if not os.path.exists(f"{LOCAL_STORAGE_PATH}/{session_id}"):
        os.makedirs(f"{LOCAL_STORAGE_PATH}/{session_id}")

    print(f"Capturing video from : {video_path}")
    vidcap = cv2.VideoCapture(video_path)
    fps = vidcap.get(cv2.CAP_PROP_FPS)  # Get the frames per second
    
    print(f"FPS {fps}")
     
    frame_interval = int(fps * 1)  # Extract frame every 10 seconds
    frame_interval = 2 
    
 

    count = 0
    success, image = vidcap.read()

    if success:
      previous_histogram = cv2.calcHist([image], [0, 1, 2], None, [8, 8, 8], [0, 256, 0, 256, 0, 256])
      previous_histogram = cv2.normalize(previous_histogram, previous_histogram).flatten()
    
    
    last_scene_change = 0
    offset_counter = 0
    detected = True
    
    # Get video properties
    total_frames = int(vidcap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = int(vidcap.get(cv2.CAP_PROP_FPS)) if vidcap.get(cv2.CAP_PROP_FPS) > 0 else 30  # Default to 30 fps if unknown
    duration = total_frames / fps if fps > 0 else 0  # Video duration in seconds

    print(f"Video Loaded: {video_path}")
    print(f"Total Frames: {total_frames} | FPS: {fps} | Duration: {duration:.2f}s")

    frame_count = 0
    start_time = time.time()
    
    while True:

        success, image = vidcap.read()
        if not success:
            break  # End of video
       
        # Move to the next frame
        count += 1

        if count % frame_interval == 0:

            # based on Breakthrough/PySceneDetect 

            histogram = cv2.calcHist([image], [0, 1, 2], None, [8, 8, 8], [0, 256, 0, 256, 0, 256])
            histogram = cv2.normalize(histogram, histogram).flatten()

            d = cv2.compareHist(previous_histogram, histogram, cv2.HISTCMP_CORREL)
            current_time = vidcap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0


            if (detected and offset_counter == OFFSET):
            

                frame_filename = f"{LOCAL_STORAGE_PATH}/{session_id}/{count}.jpg"
                print(f"\nTaking frame {count}...")
                cv2.imwrite(frame_filename, image)  # Save the frame as a .jpg file
                
                # Create a unique path for OSS storage
                job_id = str(uuid.uuid4())
                creation_date = datetime.now(tz=timezone.utc)
                timecode = datetime.now(ZoneInfo(TIMEZONE))
                status = "Pending"
                oss_path = f"frames/{session_id}/{job_id}.jpg"

                # Upload to OSS
                oss_url = upload_to_oss(frame_filename, oss_path)

                # Insert data into SQL Server
                insert_job_into_db(session_id, job_id, creation_date, status, oss_path, count, timecode)

                # Remove the local file after uploading
                #os.remove(frame_filename)
                print(f"Frame {frame_filename} processed and uploaded successfully to {oss_path}")

                last_scene_change = current_time
                
                detected = False
                
            elif (d < PRECISION):
                time_stamp = timedelta(seconds=current_time)
                formatted_time = str(time_stamp)
            
                print(f"Detected change at {formatted_time} frame: {count}.")
                detected = True
                offset_counter = 0 


            # Calculate progress
            elapsed_time = time.time() - start_time
            progress = (frame_count / total_frames) * 100 if total_frames > 0 else 0
            estimated_total_time = (elapsed_time / (frame_count + 1)) * total_frames if frame_count > 0 else 0
            remaining_time = estimated_total_time - elapsed_time

            # Print progress
            print(f"Frame {frame_count}/{total_frames} ({progress:.2f}%) - ETA: {remaining_time:.2f}s                                                   ", end="\r")

            previous_histogram = histogram
            offset_counter=offset_counter+1
            frame_count=frame_count+1


    vidcap.release()
    print(f"\nExtraction completed: {frame_count} frames saved.")


if __name__ == "__main__":


    if len(sys.argv) < 3:
            print("Usage: python app_mcf_file.py <video_file> <session_id>")
    else:
        video_file = sys.argv[1]
        session_id = sys.argv[2] 
        creation_date = datetime.now(tz=timezone.utc)
        insert_session(session_id,creation_date,video_file)
        extract_frames(video_file,session_id)


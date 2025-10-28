from elasticsearch import Elasticsearch
from dotenv import load_dotenv, find_dotenv
import os
import sys

# Load environment variables from .env
load_dotenv(find_dotenv())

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
STREAM_ID = os.getenv('STREAM_ID')

print(f"ELASTICSEARCH_HOST: {ELASTICSEARCH_HOST}")
es = Elasticsearch([ELASTICSEARCH_HOST],basic_auth=(ELASTICSEARCH_USER, ELASTICSEARCH_PASSWORD))

# Function to delete an index
def delete_index(index_name):
    try:
        if es.indices.exists(index=index_name):
            es.indices.delete(index=index_name)
            print(f"Index '{index_name}' deleted successfully.")
        else:
            print(f"Index '{index_name}' does not exist.")
    except Exception as e:
        print(f"Error deleting index '{index_name}': {e}")

# Function to create an index
def create_index(index_name, mappings=None, settings=None):
    try:
        if es.indices.exists(index=index_name):
            print(f"Index '{index_name}' already exists.")
        else:
            es.indices.create(index=index_name, body={
                "settings": settings or {},
                "mappings": mappings or {}
            })
            print(f"Index '{index_name}' created successfully.")
    except Exception as e:
        import traceback
        print(traceback.print_exc())
        print(f"Error creating index '{index_name}': {e}")

def delete_sportcontent(doc_id):

    # Define the index and document ID
    index = INDEX_VIDEOSESSIONS

    # Fetch the document to confirm existence (optional but recommended)
    doc = es.get(index=index, id=doc_id)
    print("removing sport content from ", doc_id)

    # Update the document to empty the sport_content attribute
    update_body = {
        "doc": {
            "status": "OFF",
            "last_timecodes": {},
            "sport_content": []
        }
    }

    response = es.update(index=index, id=doc_id, body=update_body)



def delete_pending_frames(doc_id):

    try:
        # Define the index and document ID
        index = INDEX_VIDEOSESSIONS
        # Fetch the document to confirm existence (optional but recommended)
        doc = es.get(index=index, id=doc_id)

        if (doc is not None):
            stream_id = doc['_source']['channel']

            delete_query = {
                "query": {
                    "bool": {
                        "must": [
                            {"match": {"stream_id.keyword": stream_id}}
                        ]
                    }
                }
            }    

            # Perform the delete operation
            response = es.delete_by_query(index=INDEX_FRAMES, body=delete_query)
            print(f"Frames for {stream_id} deleted successfully.")
            response = es.delete_by_query(index=INDEX_TRANSCRIPTIONS, body=delete_query)
            print(f"Transcriptions for {stream_id} deleted successfully.")
            
    except Exception as e:
        print(f"Error deleting frames for '{doc_id}': {e}")

# Function to delete an index
def delete_index_with_filter(index_name, videosession_id):
    try:
        if es.indices.exists(index=index_name):

            delete_query = {
                "query": {
                    "bool": {
                        "must": [
                            {"match": {"videosession_id": videosession_id}}
                        ]
                    }
                }
            }    


            # Perform the delete operation
            response = es.delete_by_query(index=index_name, body=delete_query)

            print(f"Index '{index_name}' for {videosession_id} deleted successfully.")
        else:
            print(f"Index '{index_name}' does not exist.")

    except Exception as e:
        print(f"Error deleting index '{index_name}': {e}")

def delete_news_with_filter(index_name, videosession_id):
    try:
        if es.indices.exists(index=index_name):

            delete_query = {
                "query": {
                    "bool": {
                        "must": [
                            {"match": {"metadata.videosession_id": videosession_id}}
                        ]
                    }
                }
            }    


            # Perform the delete operation
            response = es.delete_by_query(index=index_name, body=delete_query)

            print(f"Index '{index_name}' for {videosession_id} deleted successfully.")
        else:
            print(f"Index '{index_name}' does not exist.")

    except Exception as e:
        print(f"Error deleting index '{index_name}': {e}")        

# Example usage
if __name__ == "__main__":
    indexes_to_remove = [INDEX_NEWS, INDEX_VIDEOLOGS, INDEX_VIDEOSESSIONS, INDEX_TRANSCRIPTIONS, INDEX_FRAMES],
    indexes_to_create = [
        {"name": INDEX_NEWS},
        {"name": INDEX_VIDEOLOGS},
        {"name": INDEX_VIDEOSESSIONS},
        
        {"name": INDEX_TRANSCRIPTIONS},
        {"name": INDEX_FRAMES},
        
        {"name": INDEX_EVENT_UNITS},
    ]
     # Remove indexes
    if len(sys.argv)==1:
        for index in indexes_to_remove:
            delete_index(index)

    # Create indexes
    for index in indexes_to_create:
        create_index(index_name=index["name"], mappings=index.get("mappings"))

    if len(sys.argv)>1:
        # delete_sportcontent(sys.argv[1])
        # delete_pending_frames(sys.argv[1])
        delete_news_with_filter(INDEX_NEWS,sys.argv[1])
        for index in indexes_to_remove:
            delete_index_with_filter(index,sys.argv[1])

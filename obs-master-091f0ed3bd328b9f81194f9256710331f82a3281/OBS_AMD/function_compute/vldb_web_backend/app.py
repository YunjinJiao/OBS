from flask import Flask
from flask import request, jsonify, Response, abort
from elasticsearch import Elasticsearch
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from langchain_core.output_parsers import JsonOutputParser
from langchain.agents import AgentExecutor, create_structured_chat_agent
from langchain import hub
from langchain.chains import RetrievalQA
from langchain.chains.conversation.memory import ConversationBufferMemory
from langchain_community.chat_message_histories import ChatMessageHistory
from langchain_community.agent_toolkits.load_tools import load_tools
from langchain_community.vectorstores.elasticsearch import ElasticsearchStore
from langchain.tools import BaseTool, StructuredTool, tool
import os
import base64
import uuid
import oss2
import json
import numpy as np
import re
import dateparser

REQUEST_ID_HEADER = 'x-fc-request-id'

app = Flask(__name__)
app.config['UPLOAD_FOLDER'] = '.'  # or any valid temp dir
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # optional file size limit

ELASTICSEARCH_INTERNAL_HOST = ""
ELASTICSEARCH_USER = "xxx"
ELASTICSEARCH_PASSWORD = "xxx"
TIMEZONE="Europe/Paris"

INDEX_FRAMES = "frames"
INDEX_FRAMES_SESSIONS = "frames_sessions"
INDEX_VIDEOSESSIONS = "videosessions"
INDEX_EVENT_UNITS = "event_units"
INDEX_NEWS = "news"
INDEX_TRANSCRIPTIONS = "transcriptions"
INDEX_VIDEOLOGS = "videologs"

ALIBABA_CLOUD_STUDIO_API_KEY="sk-xxx"
ALIBABA_CLOUD_STUDIO_BASE_URL="https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
ALIBABA_CLOUD_STUDIO_LLM_MODEL=""
ALIBABA_CLOUD_STUDIO_VL_MODEL=""

ALIBABA_ACCESS_KEY_ID="xxx"
ALIBABA_ACCESS_KEY_SECRET="xxx"
ALIBABA_ENDPOINT="oss-eu-central-1.aliyuncs.com"
ALIBABA_BUCKET=""

os.environ["LANGCHAIN_TRACING_V2"]="true"
os.environ["LANGCHAIN_API_KEY"]="xxxx"
os.environ["LANGCHAIN_PROJECT"]="AMD-FC-API"


llm = ChatOpenAI(
    api_key=ALIBABA_CLOUD_STUDIO_API_KEY, # If you have not configured the environment variable, replace DASHSCOPE_API_KEY with your API key
    base_url=ALIBABA_CLOUD_STUDIO_BASE_URL, # Replace https://dashscope-intl.aliyuncs.com/compatible-mode/v1 with the base_url of the DashScope SDK
    model=ALIBABA_CLOUD_STUDIO_LLM_MODEL
    )

emb  = OpenAIEmbeddings(model="text-embedding-3-large")

prompt = hub.pull("vs_questions_1")
conversation = (prompt | llm  | JsonOutputParser()).with_config({"tags": [ALIBABA_CLOUD_STUDIO_LLM_MODEL]})

# Simple ApiKey repository. key and user.
users_db = {'T092VWpwUUJqclVvR0pWTlhDSWk6TEgzTFVabnVScXV3dHF4Q0xmSEthQQ==': 'obs'}

# databases available, name and prefix.
db_db = {'default': '', 'b2022': 'b2022_','testing':'proto_'}

# Database connection function
def connect_to_db():
    conn = Elasticsearch([ELASTICSEARCH_INTERNAL_HOST],basic_auth=(ELASTICSEARCH_USER, ELASTICSEARCH_PASSWORD))
    return conn

# Define a route for the chatbot API
@app.route('/get_videosessions', methods=['POST'])
def get_videosessions():

    # Get the input question from the request JSON body
    conn = connect_to_db()
    data = request.get_json()

    title_wildcard = data.get('title')
    doc_type = data.get('type')
    start_dt = data.get('real_start')
    end_dt = data.get('real_end')

    # Status filter
    status = data.get('status')
    status_list = None
    if (status=="on"):
        status_list = [ "ON" ]
    elif (status=="off"):
        status_list = ["OFF"]


    must_clauses   = []
    filter_clauses = []


    # ----- must -------------------------------------------------------------
    if title_wildcard:
        # if the user passed a string of digits, treat it as an ID lookup
        if title_wildcard.isdigit():
            must_clauses.append({
                "term": { "_id": title_wildcard }
            })
        else:
            # otherwise do a wildcard search on title
            must_clauses.append({
                "wildcard": { "title": f"*{title_wildcard}*" }
            })

    # ----- filters ----------------------------------------------------------
    if status_list:                       # [] or None means “match any status”
        filter_clauses.append(
            {"terms": {"status.keyword": status_list}}
        )

    if doc_type:
        filter_clauses.append(
            {"term": {"type.keyword": doc_type}}
        )

    # ----- DATE WINDOW ------------------------------------------------------
    # Treat a missing bound as ‑∞ / +∞ respectively.
    # Change `start_date` / `end_date` to your actual field names.
    if start_dt or end_dt:
        # ------------- overlap variant (start_date ≤ end_dt  &&  end_date ≥ start_dt)
        overlap_filters = []
        if end_dt:
            overlap_filters.append({"range": {"bs_end": {"lte": end_dt}}})
        if start_dt:
            overlap_filters.append({"range": {"bs_start":   {"gte": start_dt}}})
        if overlap_filters:
            filter_clauses.extend(overlap_filters)

    print(data)
    INDEX_NAME = translate_collection_to_local(INDEX_VIDEOSESSIONS)
    query = {
        "query": {
            "bool": {
                "must": must_clauses,
                "filter": filter_clauses
            }
        },
        "sort": [
            {"bs_start": {"order": "asc"}}  # Sort by bs_start in ascending order
        ],
        "size": 100
    }
    
    response = conn.search(index=INDEX_NAME, body=query)
    print("Received %s videosessions", str(len(response["hits"]["hits"])))
    return jsonify({"response": response["hits"]["hits"]}), 200    


# Define a route for the chatbot API
@app.route('/get_frame_session_list', methods=['POST'])
def get_frame_session_list():

    # Get the input question from the request JSON body
    conn = connect_to_db()
    data = request.get_json()
 
    criteria = data.get('session_id')

    print(data)
    print("Getting all frames sessions for search %s", criteria)

    INDEX_NAME = translate_collection_to_local(INDEX_FRAMES_SESSIONS)

    query = {
        "query": {
            "bool": {
                "must": [
                    {
                        "wildcard": {
                            "session_id": f"*{criteria}*"
                        }
                    }
                ]
            }
        },
        "sort": [
            {"creation_date": {"order": "desc"}} 
        ],
        "size": 1000
    }

    response = conn.search(index=INDEX_NAME, body=query)


    print("Received %s sessions list", str(len(response["hits"]["hits"])))

    return jsonify({"response": response["hits"]["hits"]}), 200



# Define a route for the chatbot API
@app.route('/get_session_frames', methods=['POST'])
def get_session_frames():


    data = request.get_json()
 
    session_id = data.get('session_id')

    timecode = data.get('timecode')

    # Get the input question from the request JSON body
    conn = connect_to_db()
   
    print(request)
    print(f"Getting frames from session: {session_id}")

    INDEX_NAME = translate_collection_to_local(INDEX_FRAMES)

    query = {
        "query": {
            "bool": {
                    "filter": [
                        { "range": { "timecode": { "gt": timecode } } },
                        { "term": { "session_id.keyword": session_id } }
                    ]
                }
        },
        "sort": [
            {"timecode": {"order": "desc"}}  # Sort by timecode in ascending order
        ],
        "size": 5000
    }

    response = conn.search(index=INDEX_NAME, body=query)

    return jsonify({"response": response["hits"]["hits"]}), 200



# Define a route for the chatbot API
@app.route('/get_videologs', methods=['POST'])
def get_videologs():
    data = request.get_json()
 
    session_id = data.get('session_id')
    timecode = data.get('timecode')

    # Get the input question from the request JSON body
    conn = connect_to_db()
   
    print(data)
    print(f"Getting videologs from session: {session_id}")

    INDEX_NAME = translate_collection_to_local(INDEX_VIDEOLOGS)

    query = {
        "query": {
            "bool": {
                    "filter": [
                        { "range": { "timecode": { "gt": timecode } } },
                        { "term": { "videosession_id": session_id } }
                    ]
                }
        },
        "sort": [
            {"timecode": {"order": "desc"}}  # Sort by timecode in ascending order
        ],
        "size": 5000
    }
    print (query)
    response = conn.search(index=INDEX_NAME, body=query)

    return jsonify({"response": response["hits"]["hits"]}), 200


# Define a route for the chatbot API
@app.route('/search', methods=['POST'])
def search():

    # Get the input question from the request JSON body
    conn = connect_to_db()
    data = request.get_json()

    query = data.get('question')

    INDEX_NAME = translate_collection_to_local(INDEX_NEWS)

    """Run a kNN vector search and return the hits list."""
    q_vec = embed(query, emb)
    response = conn.search(
        index = INDEX_NAME,
        knn   = {
            "field": "vector",
            "query_vector": q_vec,
            "k": 10,
            "num_candidates": 100,
        },
        _source = {            # which fields to return
            "includes": ["text","metadata"],
        },
    )

    print (response)
    # Extract and return documents with id, videosessions, and timecode
    news = [
        {
            "id": hit["_id"],
            "timecode": hit["_source"]["metadata"]["timecode"],
            "timecode_out": hit["_source"]["metadata"]["timecode_out"],
            "stream_id": hit["_source"]["metadata"]["stream_id"],
            "videosession_id": hit["_source"]["metadata"]["videosession_id"],
            "title": hit["_source"]["metadata"]["title"],
            "relevance": hit["_source"]["metadata"]["relevance"] if "relevance" in hit["_source"]["metadata"] else 0,
            "summary": hit["_source"].get("text"),
            "_score": hit["_score"]
        }
        for hit in response["hits"]["hits"]
    ]

    print(f"Received {str(len(news))} news for query {query}")

    return jsonify({"response": news}), 200

# Define a route for the chatbot API
@app.route('/agent', methods=['POST'])
def agent():
    
    data = request.get_json()
    query = data.get('question')
    tools =  load_tools(["llm-math"], llm=llm)  + [find_from_news, find_video_sessions]
    memory = ConversationBufferMemory(memory_key="chat_history", return_messages=True)
    prompt = hub.pull("vldb_structured_agent_chat_v1")
    agent = create_structured_chat_agent(llm, tools, prompt)
    agent_exec = AgentExecutor(
        agent=agent, 
        tools=tools, 
        verbose=True, 
        memory=memory, 
        handle_parsing_errors=True, 
        max_iterations = 4,
        max_execution_time=60  # stops after 60 seconds
        )
    response = agent_exec.invoke({"input": query})
    return jsonify({"response": response['output']}), 200



@tool("find_video_sessions", return_direct=False)
def find_video_sessions(query: str) -> list:
    """
    Searches the videosession id using the following filters.
    Recognized filters (ANDed together):
      • id / video session id        → e.g. "id 11" or "session id 11"
      • fops                   → "fops ASP" refers to the field of play code
      • status                 → "status OFF" or "status ON", meaning they are currently live of not. by default "OFF"
      • type                   → "type VS"
      • vstype                 → "vstype Live"
      • videofeed              → "videofeed C08-YAS.1.U"
      • title                  → title phrase in quotes:  title "ALP01 M Downhill" or "CUR01 AUS-USA Mixed Doubles #1 - Round Robin", by default use this field to locate a videosession. Use the sport code instead of the actual sport name, (e.g. use CUR instead of curling)
      • rsc                    → exact RSC or Document Code(s) like "ALPMDH----------------FNL-000100--"
      • bs_start / bs_end
      • real_start / real_end
      • last_processed_timecode
      • last_timecodes.*       → any of the sub-fields under last_timecodes
    Date-fields support ISO strings, YYYY-MM-DD alone (“bs_start 2022-02-07”), 
    or “field after/since <timestamp>” and “field before/until <timestamp>”.
    """
    conn = connect_to_db()
    index = translate_collection_to_local("videosessions")
    q_lower = query.lower()
    must = []

    # —— simple term / terms filters
    # id / session id
    if m := re.search(r"\b(?:id|session\s*id)\s*[:= ]\s*([0-9]+)\b", query, re.IGNORECASE):
        must.append({"term": {"id": m.group(1)}})

    # generic fields
    for field in ["channel", "fops", "status", "type", "vstype", "videofeed"]:
        vals = re.findall(rf"\b{field}\s+([A-Za-z0-9\-\._]+)\b", query, re.IGNORECASE)
        if vals:
            must.append({"terms": {field + ".keyword": vals }})

    # title (phrase match)
    if m := re.search(r'\btitle\s+"([^"]+)"', query):
        must.append({
            "wildcard": {
                "title.keyword": "*" + m.group(1) + "*"
            }
        })


    # —— date-range filters for any of these fields
    date_fields = [
        "bs_start", "bs_end",
        "real_start", "real_end"
    ]
    for field in date_fields:
        # “field after/since 2025-04-23T14:00”
        if m := re.search(rf"\b{field}\s+(?:after|since|>=)\s*([\d\-T:+]+)", q_lower):
            dt = dateparser.parse(m.group(1))
            must.append({"range": {field: {"gte": dt.isoformat()}}})
        # “field before/until 2025-04-23T15:00”
        if m := re.search(rf"\b{field}\s+(?:before|until|<=)\s*([\d\-T:+]+)", q_lower):
            dt = dateparser.parse(m.group(1))
            must.append({"range": {field: {"lte": dt.isoformat()}}})
        # plain “field 2025-04-23”
        if m := re.search(rf"\b{field}\s+(\d{{4}}-\d{{2}}-\d{{2}})\b", query):
            dt = dateparser.parse(m.group(1))
            start = datetime(dt.year, dt.month, dt.day)
            end = start + timedelta(days=1) - timedelta(seconds=1)
            must.append({"range": {field: {"gte": start.isoformat(), "lte": end.isoformat()}}})

    # build ES body
    body = {
        "query": {
            "bool": {
                "must": must
            }
        }
    } if must else {"query": {"match_all": {}}}

    # run the search
    resp = conn.search(index=index, body=body, size=1000)

    vss = [
        {
            "id":          hit["_id"],
            "title":       hit["_source"].get("title"),
            "bs_start":    hit["_source"].get("bs_start"),
            "bs_end":      hit["_source"].get("bs_end"),
            "eventname":   hit["_source"].get("eventname"),
            "status":      hit["_source"].get("status", None),
        }
        for hit in resp["hits"]["hits"]
    ]


    print(f"\nCALLING find_video_sessions(query={query!r}) → filter: {body!r}")
    # return as JSON-encoded strings
    return json.dumps(vss)



@tool("find_from_news", return_direct=False)
def find_from_news(
    query: str,
    question: str
) -> list:
    """
    Search text information about videosessions by date, channel, relevanve or videosession id. this information can be used to create any detailed content like summaries, highlights, etc.
    The query is restricted to the following fields:
      • video session id filters: “videosession 25,26”. to get the video session id, use the find_video_sessions tool
    The question should be text question related to the video sessions.
    """
    # 1) Extract date range
    now = datetime.now()
    start_dt, end_dt = None, None

    index_name = translate_collection_to_local(INDEX_NEWS)
    es_connection=connect_to_db()

    print (f"question: {question}")
    print (f"query: {query}")

    q_lower = query.lower()
    if m := re.search(r"last (\d+) minutes", q_lower):
        minutes = int(m.group(1))
        end_dt   = now
        start_dt = now - timedelta(minutes=minutes)

    # 2) Channel filter
    channels = re.findall(r"channel\s+([A-Za-z0-9_-]+)", query, re.IGNORECASE)

    # 3) Video session IDs
    vsids = re.findall(r"videosession[s]?\s+([0-9, ]+)", q_lower)
    videosession_ids = []
    if vsids:
        videosession_ids = re.split(r"[,\s]+", vsids[0].strip())

    # 4) Minimum relevance
    min_relevance = None
    if m := re.search(r"relevance\s*(?:>=|≥)\s*([1-5])", query):
        min_relevance = int(m.group(1))
    elif "most relevant" in q_lower:
        min_relevance = 5

    # 5) Build ES bool filter
    must_clauses = []

    # — Use ISO-8601 timecode for range queries
    if start_dt or end_dt:
        range_f = {}
        if start_dt:
            range_f["gte"] = start_dt.isoformat()
        if end_dt:
            range_f["lte"] = end_dt.isoformat()
        must_clauses.append({"range": {"metadata.timecode": range_f}})

    if channels:
        must_clauses.append({"terms": {"metadata.stream_id": channels}})

    if videosession_ids:
        must_clauses.append({"terms": {"metadata.videosession_id": videosession_ids}})

    if min_relevance is not None:
        must_clauses.append({"range": {"metadata.relevance": {"gte": min_relevance}}})

    filter_query = {"bool": {"must": must_clauses}} if must_clauses else {}

    # right after you build `filter_query`:
    if must_clauses:
        count_resp = es_connection.count(
            index=index_name,
            body={  
                "query": 
                    filter_query
            }
        )
        print(f"{count_resp['count']} docs match the metadata filter")

    print (must_clauses)

    print (f"\nCALLING find_from_news with metadata-filter: {filter_query!r}")
    # 6) Run retrieval with pre-filter
    vectorstore = ElasticsearchStore(
        embedding=emb,
        vector_query_field="vector",
        query_field="text",
        index_name=index_name,
        es_connection=es_connection,
    )
    retriever = vectorstore.as_retriever(
        search_type="similarity",
        search_kwargs={"k": 120, "fetch_k": 500, "filter": filter_query}
    )
    qa_chain = RetrievalQA.from_chain_type(
        llm,
        retriever=retriever,
        return_source_documents=True
    )

    print(f"\nCALLING find_from_news with metadata-filter: {filter_query!r}")
    result = qa_chain.invoke({"query": question})
    return result["result"]


def embed(text: str, embedder) -> list[float]:
    """Embed the query text with OpenAI and return a *unit-normalized* vector."""
    vec = np.array(embedder.embed_query(text), dtype="float32")
    return (vec / np.linalg.norm(vec)).tolist()          # cosine similarity



# Define a route for the chatbot API
@app.route('/get_news', methods=['POST'])
def get_news():

    # Get the input question from the request JSON body
    conn = connect_to_db()
    data = request.get_json()
 
    videosession_id = data.get('videosession_id')

    from_date = "1970-01-01T00:00:00Z"

    if ("from" in data):
        from_date = data.get('from')
        print(f"Getting all news for videosession_id {videosession_id} from {from_date} ")
    else:
        print(f"Getting all news for videosession_id {videosession_id}")

    INDEX_NAME = translate_collection_to_local(INDEX_NEWS)

    query = {
        "_source": ["metadata.timecode", "text","metadata.title","metadata.timecode_out","metadata.stream_id","metadata.relevance"],
        "query": {
            "bool": {
                "must": [
                    {"term": {"metadata.videosession_id": videosession_id}},  # Check if session_id is in the videosessions array
                    {"range": {"metadata.timecode": {"gt": from_date}}},      # Filter for timecode > current time
                ]
            }
        },        
        "sort": [
            {"metadata.timestamp": {"order": "asc"}}  # Sort by timecode in ascending order
        ],
            "size": 1000
    }

    response = conn.search(index=INDEX_NAME, body=query)

    # Extract and return documents with id, videosessions, and timecode
    news = [
        {
            "id": hit["_id"],
            "timecode": hit["_source"]["metadata"]["timecode"],
            "timecode_out": hit["_source"]["metadata"]["timecode_out"],
            "stream_id": hit["_source"]["metadata"]["stream_id"],
            "title": hit["_source"]["metadata"]["title"],
            "relevance": hit["_source"]["metadata"]["relevance"] if "relevance" in hit["_source"]["metadata"] else 0,
            "summary": hit["_source"].get("text")
        }
        for hit in response["hits"]["hits"]
    ]

    print("Received %s news videosession_id %s", str(len(news)), videosession_id)

    return jsonify({"response": news}), 200



@app.route('/get_frames', methods=['POST'])
def get_frames():

    # Get the input question from the request JSON body
    conn = connect_to_db()
    data = request.get_json()
 
    stream_id = data.get('stream_id')
    timecode_in = datetime.fromisoformat(data.get('start')).replace(tzinfo=ZoneInfo(TIMEZONE))
    timecode_out = datetime.fromisoformat(data.get('end')).replace(tzinfo=ZoneInfo(TIMEZONE))
    print("Getting all frames for tc_in %s and tc_out %s in %s", timecode_in, timecode_out, stream_id)

    INDEX_NAME = translate_collection_to_local(INDEX_FRAMES)

    query = {
        "_source": ["vl_text", "timecode","oss_path","stream_id", "prompt"],
        "query": {
            "bool": {
                    "filter": [
                        { "range": { "timecode": { "lte": timecode_out } } },
                        { "range": { "timecode": { "gte": timecode_in } } },
                        { "term": { "stream_id.keyword": stream_id } }
                    ]
                }
        },
        "sort": [
            {"timecode": {"order": "asc"}}  # Sort by timecode in ascending order
        ],
        "size": 1000
    }

    response = conn.search(index=INDEX_NAME, body=query)

    return jsonify({"response": response["hits"]["hits"]}), 200


@app.route('/get_transcriptions', methods=['POST'])
def get_transcriptions():

    # Get the input question from the request JSON body
    conn = connect_to_db()
    data = request.get_json()
 
    stream_id = data.get('stream_id')
    timecode_in = datetime.fromisoformat(data.get('start')).replace(tzinfo=ZoneInfo(TIMEZONE))
    timecode_out = datetime.fromisoformat(data.get('end')).replace(tzinfo=ZoneInfo(TIMEZONE))
    print("Getting all transcriptions for tc_in %s and tc_out %s in %s", timecode_in, timecode_out, stream_id)

    INDEX_NAME = translate_collection_to_local(INDEX_TRANSCRIPTIONS)

    query = {
        "_source": ["text", "timecode","tr_start_time","tr_end_time", "stream_id"],
        "query": {
            "bool": {
                    "filter": [
                        { "range": { "timecode": { "lte": timecode_out } } },
                        { "range": { "timecode": { "gte": timecode_in } } },
                        { "term": { "stream_id.keyword": stream_id } }
                    ]
                }
        },
        "sort": [
            {"timecode": {"order": "asc"}}  # Sort by timecode in ascending order
        ],
        "size": 1000
    }

    response = conn.search(index=INDEX_NAME, body=query)

    return jsonify({"response": response["hits"]["hits"]}), 200


def upload_to_oss(file_path, oss_path):
    # Authenticate
    auth = oss2.Auth(ALIBABA_ACCESS_KEY_ID, ALIBABA_ACCESS_KEY_SECRET)

    # Initialize the bucket
    bucket = oss2.Bucket(auth, f"https://{ALIBABA_ENDPOINT}", ALIBABA_BUCKET)

    print(f"Uploading {file_path} to OSS bucket...")

    # Upload the file
    with open(file_path, 'rb') as file:
        bucket.put_object(oss_path, file)

    print(f"Upload completed: {oss_path}")
    return f"https://{ALIBABA_BUCKET}.{ALIBABA_ENDPOINT}/{oss_path}"

# Insert data 
def insert_job_into_db(session_id, job_id, creation_date, status, oss_path, frame, timecode, context, prompt):

    connection = connect_to_db()

    INDEX_NAME = translate_collection_to_local(INDEX_FRAMES)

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
            "stream_id": "FILE",
            "session_id": "PLAYGROUND",
            "context": context,
            "prompt": prompt
        }

        print (document)
        # Insert or update document by Id
        response = connection.index(
            index=INDEX_NAME,
            id=document["job_id"],  # Use the Id field as the document ID
            body=document
        )
        print("Document inserted/updated successfully:", response)

    except ConnectionError:
        print("Failed to connect to Elasticsearch. Please check the configuration.")
    except NotFoundError:
        print(f"Index '{INDEX_NAME}' not found and could not be created.")
    except Exception as e:
        print(f"An error occurred: {e}")



# HTML Template for the form
@app.route('/frame_upload', methods=['POST'])
def frame_upload():

    data = request.get_json()

    # Get the uploaded file and prompt
    filename = data.get('fileName')
    prompt =  data.get('prompt')
    session_id = data.get('session_id')
    base64_content = data.get('fileContentBase64')

    if not all([filename, base64_content]):
        return jsonify({"error": "Missing file data"}), 400

    try:
        file_bytes = base64.b64decode(base64_content)

        job_id = str(uuid.uuid4())

        # Secure the filename and save the file locally
        frame_filename = os.path.join(app.config['UPLOAD_FOLDER'], job_id)
        with open(frame_filename, 'wb') as f:
            f.write(file_bytes)    

       
        if (os.path.isfile(frame_filename)):
            print ("succesfully saved to", frame_filename)

        # Create a unique path for OSS storage
        
        creation_date = datetime.now(tz=timezone.utc)
        timecode = datetime.now(ZoneInfo(TIMEZONE))
        status = "Pending"
        oss_path = f"frames/{session_id}/{job_id}.jpg"

        # Upload to OSS
        oss_url = upload_to_oss(frame_filename, oss_path)

        # Insert data into SQL Server
        insert_job_into_db(session_id, job_id, creation_date, status, oss_path, 1, timecode, "", prompt)

        # os.remove(frame_filename)

        return jsonify({"_id": job_id}), 200
    except Exception as e:
        print(f"An error occurred: {e}")
        return jsonify({"error": str(e)}), 500


# Define a route for the chatbot API
@app.route('/query', methods=['POST'])
def query():

    # Get the input question from the request JSON body
    conn = connect_to_db()
    data = request.get_json()
 
    print(data)
    question = data.get('question')
    videosession_id = data.get('videosession_id')

    print("Received question: %s for videosession_id %s", question, videosession_id)

    INDEX_NAME = translate_collection_to_local(INDEX_NEWS)

    query = {
        "_source": ["metadata.timecode", "text"],
        "query": {
            "term": {
                "metadata.videosession_id": videosession_id
            }
        },
        "sort": [
            {"metadata.timestamp": {"order": "asc"}}  # Sort by timecode in ascending order
        ],
            "size": 1000
    }

    response = conn.search(index=INDEX_NAME, body=query)

    context = "\n".join(f"{item_elem['_source']['metadata']['timecode']}: {item_elem['_source']['text']}" for item_elem in response["hits"]["hits"])

    result = conversation.invoke(
                {
                "current_time": datetime.now(),
                "context": context,
                "question": question        
                })

    print("Received answer: %s", result)

    # Ensure a question is provided
    if not question:
        return jsonify({"error": "No question provided"}), 400
    
    return jsonify({"response": result}), 200


@app.route("/document/<string:collection>/<string:doc_id>", methods=["GET"])
def get_document(collection, doc_id):
    try:
        conn = connect_to_db()
        # Fetch the document from the specified index
        response = conn.get(index=translate_collection_to_local(collection), id=doc_id)
        return jsonify({
            "status": "success",
            "data": response["_source"]
        }), 200
    except NotFoundError:
        return jsonify({
            "status": "error",
            "message": f"Document with id '{doc_id}' not found in collection '{collection}'."
        }), 404
    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500

@app.route("/document/<string:collection>/<string:doc_id>", methods=["PUT"])
def put_document(collection, doc_id):
    try:
        
        updated_data = request.get_json(force=True)

        if not updated_data:
            return jsonify({
                "status": "error",
                "message": "Request must contain a valid JSON body."
            }), 400

        conn = connect_to_db()

        # Check if the document exists
        if not conn.exists(index=translate_collection_to_local(collection), id=doc_id):
            return jsonify({
                "status": "error",
                "message": f"Document with id '{doc_id}' not found in collection '{collection}'."
            }), 404

        
        # Update the document
        conn.index(index=translate_collection_to_local(collection), id=doc_id, body=json.loads(updated_data))

        return jsonify({
            "status": "success",
            "message": f"Document '{doc_id}' in '{collection}' updated successfully.",
            "updated_fields": updated_data
        }), 200

    except NotFoundError:
        return jsonify({
            "status": "error",
            "message": f"Document with id '{doc_id}' not found in collection '{collection}'."
        }), 404
    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500        


# NOT TESTED
@app.route("/document/<string:collection>/<string:doc_id>", methods=["PATCH"])
def patch_document(collection, doc_id): 
    try:
        
        updated_data = request.get_json(force=True)

        if not updated_data:
            return jsonify({
                "status": "error",
                "message": "Request must contain a valid JSON body."
            }), 400

        conn = connect_to_db()

        # Check if the document exists
        if not conn.exists(index=translate_collection_to_local(collection), id=doc_id):
            return jsonify({
                "status": "error",
                "message": f"Document with id '{doc_id}' not found in collection '{collection}'."
            }), 404

        
        # Update the document
        conn.update(index=translate_collection_to_local(collection), id=doc_id, doc=json.loads(updated_data))

        return jsonify({
            "status": "success",
            "message": f"Document '{doc_id}' in '{collection}' updated successfully.",
            "updated_fields": updated_data
        }), 200

    except NotFoundError:
        return jsonify({
            "status": "error",
            "message": f"Document with id '{doc_id}' not found in collection '{collection}'."
        }), 404
    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500        

@app.route("/document/<string:collection>/<string:doc_id>", methods=["DELETE"])
def delete_document(collection, doc_id):
    try:
        conn = connect_to_db()

        # Check if the document exists
        if not conn.exists(index=translate_collection_to_local(collection), id=doc_id):
            return jsonify({
                "status": "error",
                "message": f"Document with id '{doc_id}' not found in collection '{collection}'."
            }), 404

        
        # Update the document
        conn.delete(index=translate_collection_to_local(collection), id=doc_id)

        return jsonify({
            "status": "success",
            "message": f"Document '{doc_id}' in '{collection}' deleted successfully.",
        }), 200

    except NotFoundError:
        return jsonify({
            "status": "error",
            "message": f"Document with id '{doc_id}' not found in collection '{collection}'."
        }), 404
    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500        

def translate_collection_to_local(collection):

    if (collection == "frames"):
        return current_db + INDEX_FRAMES
    if (collection == "frames_sessions"):
        return current_db + INDEX_FRAMES_SESSIONS
    if (collection == "videosessions"):
        return current_db + INDEX_VIDEOSESSIONS
    if (collection == "event_units"):
        return current_db + INDEX_EVENT_UNITS
    if (collection == "news"):
        return current_db + INDEX_NEWS
    if (collection == "transcriptions"):
        return current_db + INDEX_TRANSCRIPTIONS
    if (collection == "videologs"):
        return current_db + INDEX_VIDEOLOGS

    return "NULL"


def authenticate_api_key(api_key):
    return users_db.get(api_key)

def authenticate_db(db):
    return db_db.get(db)    

@app.before_request
def before_request():
    api_key = request.headers.get('ApiKey')
    if not api_key or not authenticate_api_key(api_key):
        return jsonify({'error': 'Unauthorized'}), 401

    db = request.headers.get('Db')
    global current_db

    if not db or not authenticate_db(db):
        current_db = authenticate_db('default')
    else:
        current_db = authenticate_db(db)

    print (f"using db prefix: {current_db}")

if __name__ == '__main__':
        app.run(host='0.0.0.0',port=9000)

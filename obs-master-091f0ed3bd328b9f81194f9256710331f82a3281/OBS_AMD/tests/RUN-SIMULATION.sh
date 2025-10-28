# REM THIS SCRIPT CANNOT BE RUN STANDALONE. IT WILL BE CALLED FROM A SESSION PACKAGE
export videofile=$1
export videostart=$2
export bdffiles=$3
export bdfstart=$4
export bdfvideosessionsid=$5

export audiotrack=$6
export rtsp_url="rtsp://localhost:8554/mystream"



echo -e "\nCurrent directory: $(pwd)"
export pwd_path=$(pwd)/logs
# rm -rf $pwd_path && mkdir $pwd_path


# 1. reset
echo -e "\n1.Resetting videosession $bdfvideosessionsid"
python reset.py $bdfvideosessionsid



# 2. rtsp streaming
echo -e "\n2.rtsp streaming started $rtsp_url"
# mediamtx
cd ../../mediamtx && ./mediamtx > ${pwd_path}/mediamtx.log 2>&1 & MEDIAMTX_PID=$!
echo "mediamtx started (PID: $MEDIAMTX_PID)"
# ffmpeg
# ffmpeg -re -ss $videostart -i $videofile  -map 0:v:0 -map 0:a:$audiotrack -c:v copy -c:a copy  \
#     -f rtsp -rtsp_transport tcp $rtsp_url > ${pwd_path}/ffmpeg.log 2>&1 & FFMPEG_PID=$!

ffmpeg -re -ss $videostart -i $videofile  -map 0:v:0 -map 0:a:$audiotrack  \
    -c:v libx264 \
    -preset fast \
    -profile:v baseline \
    -level 3.0 \
    -g 25 \
    -keyint_min 25 \
    -b:v 1500k \
    -maxrate 1500k \
    -bufsize 3000k \
    -refs 1 \
    -bf 0 \
    -c:a aac \
    -b:a 128k \
    -muxdelay 0.1 \
    -f rtsp -rtsp_transport tcp $rtsp_url > ${pwd_path}/ffmpeg.log 2>&1 & FFMPEG_PID=$!
echo "ffmpeg started (PID: $FFMPEG_PID)"



# 3. event_processor
echo -e "\n3. event_processor started"
cd ../components/event_processor/ && python -u ../../components/event_processor/app.py now  > ${pwd_path}/event_processor.log 2>&1 & EVENT_PROCESSOR_PID=$!
echo "event_processor started (PID: $EVENT_PROCESSOR_PID)"



# # 4. web_news
# echo -e "\n4. web_news started"
# cd ../components/web_news/ && python -u ../../components/web_news/app.py > ${pwd_path}/web_news.log 2>&1 & WEB_NEWS_PID=$!
# echo "web_news started (PID: $WEB_NEWS_PID)"



# 5. bdf-receiver
echo -e "\n5. bdf-receiver started"
cd ../components/bdf_receiver/ && python -u ../../components/bdf_receiver/app.py > ${pwd_path}/bdf_receiver.log 2>&1 & BDF_RECEIVER_PID=$!
echo "bdf-receiver started (PID: $BDF_RECEIVER_PID)"

# 6. bdf-sender
echo -e "\n6. bdf-sender started"
cd net8 && ./BDFTester -r timecode -i "../$bdffiles" -o http://127.0.0.1:5000/upload -s $bdfstart > ${pwd_path}/bdf-sender.log 2>&1 & BDF_SENDER_PID=$!
echo "bdf-sender started (PID: $BDF_SENDER_PID)"


# 7. transcription
echo -e "\n7. transcription started"
cd ../components/transcription_processor/ && python -u ../../components/transcription_processor/app.py > ${pwd_path}/transcription_processor.log 2>&1 & TRANSCRIPTION_PROCESSOR_PID=$!
echo "transcription started (PID: $TRANSCRIPTION_PROCESSOR_PID)"

# 8. video_processor
echo -e "\n8. video_processor started"
cd ../components/video_processor/ && python -u ../../components/video_processor/app.py > ${pwd_path}/video_processor.log 2>&1 & VIDEO_PROCESSOR_PID=$!
echo "video_processor started (PID: $VIDEO_PROCESSOR_PID)"

# 9. vl_processor
echo -e "\n9. vl_processor started"
cd ../components/vl_processor/ && python -u ../../components/vl_processor/app.py > ${pwd_path}/vl_processor.log 2>&1 & VL_PROCESSOR_PID=$!
echo "vl_processor started (PID: $VL_PROCESSOR_PID)"

# 10. vector_storage
echo -e "\n10. vector_storage started"
cd ../components/vector_storage/ && python -u ../../components/vector_storage/app.py > ${pwd_path}/vector_storage.log 2>&1 & VECTOR_STORAGE_PID=$!
echo "vector_storage started (PID: $VECTOR_STORAGE_PID)"

# # 11. web-backend
# echo -e "\n11. web-backend started"
# cd ../components/web_backend/ && python -u ../../components/web_backend/app.py > ${pwd_path}/web_backend.log 2>&1 & WEB_BACKEND_PID=$!
# echo "web-backend started (PID: $WEB_BACKEND_PID)"

# REM start "web" http://localhost:8888/videosession/%bdfvideosessionsid%

echo "web started http://localhost:9000/videosession/$bdfvideosessionsid"





# 保存 PID 以便后续停止
echo $MEDIAMTX_PID > /tmp/mediamtx_processor.pid
echo $FFMPEG_PID > /tmp/ffmpeg_processor.pid
echo $EVENT_PROCESSOR_PID > /tmp/event_processor.pid
# echo $WEB_NEWS_PID > /tmp/web_news_processor.pid
echo $BDF_RECEIVER_PID > /tmp/bdf_receiver.pid
echo $BDF_SENDER_PID > /tmp/bdf_sender.pid
echo $TRANSCRIPTION_PROCESSOR_PID > /tmp/transcription_processor.pid
echo $VIDEO_PROCESSOR_PID > /tmp/video_processor.pid
echo $VL_PROCESSOR_PID > /tmp/vl_processor.pid
echo $VECTOR_STORAGE_PID > /tmp/vector_storage.pid
# echo $WEB_BACKEND_PID > /tmp/web_backend.pid




echo "All services started. Press Ctrl+C to stop."

# 等待中断信号
trap 'kill $MEDIAMTX_PID $FFMPEG_PID $EVENT_PROCESSOR_PsID $BDF_RECEIVER_PID $BDF_SENDER_PID $TRANSCRIPTION_PROCESSOR_PID $VIDEO_PROCESSOR_PID $VL_PROCESSOR_PID $VECTOR_STORAGE_PID 2>/dev/null; exit' INT TERM

# trap 'kill $MEDIAMTX_PID $FFMPEG_PID $EVENT_PROCESSOR_PsID $WEB_NEWS_PID $BDF_RECEIVER_PID $BDF_SENDER_PID $TRANSCRIPTION_PROCESSOR_PID $VIDEO_PROCESSOR_PID $VL_PROCESSOR_PID $VECTOR_STORAGE_PID $WEB_BACKEND_PID 2>/dev/null; exit' INT TERM




# 保持脚本运行
wait







# start "event_processor" /d "../components/event_processor/"  python ../../components/event_processor/app.py now
# REM start "web" /d "../components/web_news/" python ../../components/web_news/app.py
# start "bdf-receiver" /d "../components/bdf_receiver/" python ../../components/bdf_receiver/app.py
# REM start "viewer" "C:\Program Files\VideoLAN\VLC\vlc.exe" rtsp://localhost:8554/mystream
# start "bdf-sender" "C:\OBS\Dev\Repos\BDFInspector\BDFTester\bin\Debug\net7.0\BDFTester.exe"  -r timecode -i %bdffiles% -o http://127.0.0.1:5000/upload -s %bdfstart%
# start "transcription" /d "../components/transcription_processor/" python ../../components/transcription_processor/app.py
# start "video_processor" /d "../components/video_processor/" python ../../components/video_processor/app.py
# start "vector-storage" /d "../components/vector_storage/" python ../../components/vector_storage/app.py
# REM start "web-backend" /d "../components/web_backend/" python ../../components/web_backend/app.py
# REM start "web" http://localhost:8888/videosession/%bdfvideosessionsid%
# c:\OBS\Tools\ffmpeg\bin\ffmpeg -re -ss %videostart% -i %videofile%  -map 0:v:0 -map 0:a:%audiotrack% -c:v copy -c:a copy -f rtsp -rtsp_transport tcp rtsp://localhost:8554/mystream

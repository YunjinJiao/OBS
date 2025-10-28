export pwd_path=$(pwd)/logs

# 1. web_news
echo -e "\n1. web_news started"
cd ../components/web_news/ && python -u ../../components/web_news/app.py > ${pwd_path}/web_news.log 2>&1 & WEB_NEWS_PID=$!
echo "web_news started (PID: $WEB_NEWS_PID)"



# 2. web-backend
echo -e "\n2. web-backend started"
cd ../components/web_backend/ && python -u ../../components/web_backend/app.py > ${pwd_path}/web_backend.log 2>&1 & WEB_BACKEND_PID=$!
echo "web-backend started (PID: $WEB_BACKEND_PID)"

# REM start "web" http://localhost:9000/videosession/%bdfvideosessionsid%

# echo "web started http://localhost:9000/videosession/$bdfvideosessionsid"



# 保存 PID 以便后续停止
echo $WEB_NEWS_PID > /tmp/web_news_processor.pid
echo $WEB_BACKEND_PID > /tmp/web_backend.pid




echo "All services started. Press Ctrl+C to stop."

# 等待中断信号
trap 'kill $WEB_NEWS_PID $WEB_BACKEND_PID 2>/dev/null; exit' INT TERM




# 保持脚本运行
wait





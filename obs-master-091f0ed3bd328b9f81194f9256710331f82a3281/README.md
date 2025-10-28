代码逻辑参考：https://yuque.alibaba-inc.com/hongxiang.thx/vhvnh0/pcg359vfkvs8ggih

# 0. 配置.env文件
参考OBS_AMD/env文件，填写对应云资源的环境变量，然后更改为 OBS_AMD/.env 文件

# 1. 下载测试资源
- bdf_tester可执行文件
下载后解压得到net8文件夹，放置到 OBS_AMD/tests 下

    https://aos-finance-singapore.oss-ap-southeast-1.aliyuncs.com/OBS/resources/bdf_tester_linux_net8.zip?OSSAccessKeyId=LTAI5tKsiJdFCuT17Q978Lz5&Expires=1753256879&Signature=4pDDUTUhKg2Vz2PRRAiXSnWyfzo%3D

- mediamtx可执行文件
下载后解压得到mediamtx文件夹，放置到 OBS_AMD/tests 下

    https://aos-finance-singapore.oss-ap-southeast-1.aliyuncs.com/OBS/resources/mediamtx.zip?OSSAccessKeyId=LTAI5tKsiJdFCuT17Q978Lz5&Expires=1753257098&Signature=kMYN%2FQhlOCVau9bpe3p6YGAPM14%3D


- 测试session
下载后直接解压得到1000904_2020TOK-ARC-SES-08ARC-1440-ARC18-M-Ind-QF-SF-F-VS000762文件夹，放置到 OBS_AMD/tests/sessions 下

    https://aos-finance-singapore.oss-ap-southeast-1.aliyuncs.com/OBS/resources/1000904_2020TOK-ARC-SES-08ARC-1440-ARC18-M-Ind-QF-SF-F-VS000762.zip?OSSAccessKeyId=LTAI5tKsiJdFCuT17Q978Lz5&Expires=1753256795&Signature=vx4%2BqKA9PJUmOcuPoNm6%2BsbTSDs%3D


- 测试session linux运行脚本替换
    将以下代码保存为start.sh脚本，放置到 OBS_AMD/tests/sessions/1000904_2020TOK-ARC-SES-08ARC-1440-ARC18-M-Ind-QF-SF-F-VS000762 下

    ```
    # @echo off
    export videofile="sessions/1000904_2020TOK-ARC-SES-08ARC-1440-ARC18-M-Ind-QF-SF-F-VS000762/video/1000904_2020TOK-ARC-SES-08ARC-1440-ARC18-M-Ind-QF-SF-F-VS000762.mp4"
    export videostart="00:03:33"
    export bdffiles="sessions/1000904_2020TOK-ARC-SES-08ARC-1440-ARC18-M-Ind-QF-SF-F-VS000762/bdf/"
    export bdfstart="2021-07-31T14:40:34"
    export bdfvideosessionsid="762"
    export audiotrack="0"
    # export STREAM_ID=DX07
    cd ../..
    # RUN-SIMULATION.bat %videofile% %videostart% %bdffiles% %bdfstart% %bdfvideosessionsid%
    # bash RUN-SIMULATION.sh $videofile $videostart $bdffiles $bdfstart $bdfvideosessionsid $audiotrack
    bash RUN-SIMULATION_all.sh $videofile $videostart $bdffiles $bdfstart $bdfvideosessionsid $audiotrack
    # echo $STREAM_ID
    ```



# 1. 构建基础镜像
```
cd dockerfile
docker build -t obs-runtime:latest .
```


# 2. 启动容器
将OBS_AMD文件夹映射到容器中，暴露前端web的9000端口
```
docker run -it --ipc=host \
  -v /root/mubai/OBS/OBS_AMD:/OBS_AMD \
  -v /etc/localtime:/etc/localtime:ro \
  -p 9000:9000 \
  --restart=always --name=obs_online \
  obs-runtime /bin/bash
```


# 3. 开始测试
```
cd /OBS_AMD/tests/sessions/1000904_2020TOK-ARC-SES-08ARC-1440-ARC18-M-Ind-QF-SF-F-VS000762
bash start.sh
```

启动后可以看到终端有以下输出,代表所有模块已经启动；

每个模块日志会保存在/OBS_AMD/tests/logs下；

最终web端可以访问9000端口查看: http://localhost:9000/videosession/762

```
Current directory: /OBS_AMD/tests

1.Resetting videosession 762
ELASTICSEARCH_HOST: http://es-cn-2bl4a6rzo0003jprh.public.elasticsearch.aliyuncs.com:9200
Index 'news' already exists.
Index 'videologs' already exists.
Index 'videosessions' already exists.
Index 'transcriptions' already exists.
Index 'frames' already exists.
Index 'event_units' already exists.
Index 'news' for 762 deleted successfully.
Index '['news', 'videologs', 'videosessions', 'transcriptions', 'frames']' for 762 deleted successfully.

2.rtsp streaming started rtsp://localhost:8554/mystream
mediamtx started (PID: 18)
ffmpeg started (PID: 19)

3. event_processor started
event_processor started (PID: 21)

4. web_news started
web_news started (PID: 22)

5. bdf-receiver started
bdf-receiver started (PID: 24)

6. bdf-sender started
bdf-sender started (PID: 26)

7. transcription started
transcription started (PID: 28)

8. video_processor started
video_processor started (PID: 30)

9. vl_processor started
vl_processor started (PID: 32)

10. vector_storage started
vector_storage started (PID: 34)

11. web-backend started
web-backend started (PID: 36)
web started http://localhost:9000/videosession/762
All services started. Press Ctrl+C to stop.
```


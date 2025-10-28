# Simulation 

## Requirements

The simulation scripts are prepared for a Windows Environment, and require the following software:

- Python 3.12
- Docker Desktop
- ffmpeg
- BDFSender tool (requires .NET framework)
- VLC for previsualization

## Installation

### Install Ubuntu 22.04 64bits - nVidia A10 - 500 Db disk

    sudo apt update
    sudo apt install libffi-dev libbz2-dev lzma liblzma-dev
    wget https://www.python.org/ftp/python/3.12.7/Python-3.12.7.tgz
    tar xzvf Python-3.12.7.tgz
    cd Python-3.12.7
    ./configure
    make
    sudo make install

    sudo python3.12 -m pip install oss2 boto3 python-dotenv
    sudo python3.12 -m pip install git+https://github.com/huggingface/transformers@21fac7abba2a37fae86106f87fcf9974fd1e3830 accelerate
    sudo python3.12 -m pip install qwen-vl-utils[decord]
    sudo python3.12 -m pip install torchvision pandas elasticsearch
    cd ..
    wget https://developer.download.nvidia.com/compute/cuda/12.6.2/local_installers/cuda_12.6.2_560.35.03_linux.run
    sudo sh cuda_12.6.2_560.35.03_linux.run

  cuda --> accept and select Install

### VL Model running locally

The module vl_processor must be running in an ECS-GPU instance to correctly process key-frames:
    
    nohup python3.12 components/vl_processor/app.py > vl_processor.log &


## Prototype
Add the sessions package to be tested into the /tests/sessions folder. Each session must contain the video, and a data folder along with a run.bat script that sets the start time of the video and the original timecode of the bdf message that matches that time in the video. For now, we use sport Id graphic message as reference.
Modify test/RUN-SIMULATION.bat to reflect the right ffmpeg, bdfsender and VLC path.

## Download packages
There should be some packages to be downloaded here: oss://amd-dev/test-sessions/

Uncompress them into /test/sessions/ folder, like: /test/sessions/1000904_2020TOK-ARC-SES-08ARC-1440-ARC18-M-Ind-QF-SF-F-VS000762/


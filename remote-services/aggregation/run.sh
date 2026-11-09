#!/bin/bash

# 定义 tmux 会话名称
SESSION_NAME="donet_serve"
APP_DIR="/home/xjm/project/Server/Donet"

tmux kill-session -t $SESSION_NAME 2>/dev/null
# 检查会话是否存在
tmux has-session -t $SESSION_NAME 2>/dev/null

if [ $? != 0 ]; then
    echo "正在创建并启动 tmux 会话: $SESSION_NAME"
    # 创建新会话但不立即进入
    tmux new-session -d -s $SESSION_NAME
    
    # 向 tmux 会话发送运行命令
    # 1. 加载 conda
    tmux send-keys -t $SESSION_NAME "source /home/xjm/miniconda3/etc/profile.d/conda.sh" C-m
    # 2. 激活环境
    tmux send-keys -t $SESSION_NAME "conda activate donet" C-m
    # 3. 进入目录
    tmux send-keys -t $SESSION_NAME "cd $APP_DIR" C-m
    # 4. 运行程序
    tmux send-keys -t $SESSION_NAME "python main.py" C-m
    
    echo "程序已在 tmux 会话 '$SESSION_NAME' 中成功启动。"
else
    echo "tmux 会话 '$SESSION_NAME' 已存在，请手动检查或使用 'tmux attach -t $SESSION_NAME' 查看。"
fi

# 提示如何查看
echo "提示: 使用 'tmux attach -t $SESSION_NAME' 进入会话查看运行情况。"

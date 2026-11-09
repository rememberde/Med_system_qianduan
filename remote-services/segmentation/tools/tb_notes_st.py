import streamlit as st
from torch.utils.tensorboard import SummaryWriter
from datetime import datetime
# pip install streamlit -i https://pypi.tuna.tsinghua.edu.cn/simple
# streamlit run tb_notes_st.py --server.port 8501

st.set_page_config(page_title="TB Notes")
log_dir = st.text_input("TB log 目录", placeholder="/full/path/to/220511")
default_tag = f"notes_{datetime.now().strftime('%m%d_%H%M%S')}"
tag = st.text_input("备注标签（tag）", value=default_tag)
text = st.text_area("备注内容", height=200)
if st.button("写入 TensorBoard"):
    if not log_dir or not text:
        st.error("目录和文本都不能为空！")
    else:
        with SummaryWriter(log_dir, flush_secs=10) as w:
            w.add_text(tag, text, global_step=0)
        st.success("✅ 写入完成，请回 TB 刷新查看。")



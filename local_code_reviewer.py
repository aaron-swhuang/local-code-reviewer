import streamlit as st
import os
import json
from unidiff import PatchSet
import glob
from xhtml2pdf import pisa
from io import BytesIO
import platform
import html 
# --------------------------------------------------------
# 新增 ReportLab 相關的字型註冊功能
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
# --------------------------------------------------------

# --- 設定 ---
PATCH_DIR = "./patches"
COMMENT_EXT = ".comments.json"

st.set_page_config(page_title="Local Patch Reviewer", layout="wide")


# --- 核心/狀態處理函式 ---

def get_all_patches(root_dir):
    """遞迴獲取所有 .patch 或 .diff 檔案"""
    pattern = str(os.path.join(root_dir, "**", "*"))
    files = glob.glob(pattern, recursive=True)
    return [f for f in files if f.lower().endswith(('.patch', '.diff'))]

def load_comments(patch_path):
    """讀取對應的 comment 檔案，返回巢狀結構"""
    comment_path = patch_path + COMMENT_EXT
    if os.path.exists(comment_path):
        try:
            with open(comment_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except json.JSONDecodeError:
            st.error(f"錯誤：無法解析 {comment_path}，已重設評論結構。")
            return {"general": "", "files": {}}
    return {"general": "", "files": {}}

def save_comments(patch_path, comments_data):
    """
    儲存 comment 到 JSON
    【修正】：重新加入清理空評論的邏輯 (只儲存非空的評論)，並確保 Session State 同步。
    """
    comment_path = patch_path + COMMENT_EXT
    
    # --- 新增：清理空評論邏輯 ---
    cleaned_comments_data = comments_data.copy()
    
    # 清理行級空評論
    for file_path in list(cleaned_comments_data.get("files", {}).keys()):
        # 僅保留 comment.strip() 不為空的評論
        cleaned_comments_data["files"][file_path] = {
            line_no: comment 
            for line_no, comment in cleaned_comments_data["files"][file_path].items() if comment.strip()
        }
        # 如果該檔案內沒有任何評論了，移除該檔案的鍵
        if not cleaned_comments_data["files"][file_path]:
            del cleaned_comments_data["files"][file_path]

    # 清理整體空評論
    if not cleaned_comments_data.get("general", "").strip():
        cleaned_comments_data["general"] = ""
    
    # 寫入檔案 (即使結構為空，檔案也保留)
    with open(comment_path, 'w', encoding='utf-8') as f:
        json.dump(cleaned_comments_data, f, indent=4, ensure_ascii=False)
    st.success(f"評論已儲存: {comment_path}")

    # **重要**: 更新 session state，使其與剛才儲存的內容一致
    st.session_state.comments = cleaned_comments_data


# --- 獨立的評論點擊處理函數 ---
def set_active_comment_line(comment_key, file_path, line_num):
    """設置當前活躍的評論行，並載入舊值到輸入框"""

    # 如果點擊的是當前活躍的行，則取消激活
    if st.session_state.active_comment_key == comment_key:
        st.session_state.active_comment_key = None
        # 注意： Streamlit 必須 Rerun 才能更新 UI 狀態
        st.rerun()
        return

    st.session_state.active_comment_key = comment_key
    
    # 載入現有評論到輸入框
    line_num_str = str(line_num)
    st.session_state.comments.setdefault("files", {}).setdefault(file_path, {})
    existing_comment = st.session_state.comments["files"][file_path].get(line_num_str, "")
    
    # 設置一個專門用於 inline text_area 的 key value
    st.session_state[f"inline_input_{comment_key}"] = existing_comment
    
    # 每次點擊都更新 form key counter，確保 UI 能夠正確響應
    st.session_state.comment_form_key_counter += 1
    
    # 觸發 Rerun 以顯示/更新評論輸入框
    st.rerun()

# --- PDF 函式 (略) ---
# 【更新】：修改 create_pdf 接受 patch_content 而不是 filename
def get_font_path():
    """嘗試尋找系統中的中文字型 (專門解決 ReportLab PostScript Outline 錯誤)"""
    system = platform.system()
    if system == "Windows":
        return "C:\\Windows\\Fonts\\msyh.ttc"
    elif system == "Darwin":
        return "/System/Library/Fonts/PingFang.ttc"
    else: 
        # Linux / Unix
        linux_paths = [
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttf", 
            "/usr/share/fonts/truetype/wqy/wqy-microhei.ttf", 
            "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.tc",
        ]
        for path in linux_paths:
            if os.path.exists(path): return path
        return None

def create_pdf(patch_name, patch_content, comments_data, comment_file_path):
    """將 Patch 內容與 Comment 轉換為 PDF binary"""
    font_path = get_font_path()
    font_name = 'ChineseFont' # ReportLab 註冊名稱
    
    if font_path and os.path.exists(font_path):
        try:
            if font_name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(font_name, font_path))
        except Exception as e:
            st.error(f"ReportLab 字型註冊失敗 ({font_path})。請檢查 ReportLab 相容性或權限。錯誤: {e}")
            return None
    else:
        st.warning(f"警告：未找到中文字型，PDF 中文字可能顯示為亂碼或方塊。嘗試路徑: {font_path}")
        font_path = "" 

    css = f"""
    <style>
        @page {{ size: A4; margin: 1cm; }}
        body {{ font-family: sans-serif; font-size: 9pt; }}
        h1 {{ color: #333; border-bottom: 2px solid #333; }}
        h2 {{ color: #555; margin-top: 20px; background-color: #eee; padding: 5px; }}
        .gen-comment {{ background-color: #e8f4f8; padding: 10px; border-left: 5px solid #007bff; margin-bottom: 20px; }}
        .diff-table {{ width: 100%; border-collapse: collapse; font-family: monospace; white-space: pre-wrap; }}
        .diff-table td {{ padding: 2px 5px; border-left: 1px dotted #ccc; line-height: 1.2; vertical-align: top; }}
        .line-num {{ width: 25px; text-align: right; background-color: #f0f0f0; color: #888; padding-right: 10px; }}
        .added {{ background-color: #e6ffec; }}
        .removed {{ background-color: #ffebe9; }}
        .comment-row {{ background-color: #fff3cd; color: #856404; font-style: italic; }}
        .active-line {{ border: 1px solid #007bff; }} 
        
        /* 由於我們在 Python 中顯式註冊了字型，這裡不再需要 @font-face */
        body {{ font-family: '{font_name}', sans-serif; }}
    </style>
    """
    
    # 從內容載入 PatchSet
    try:
        patch = PatchSet.from_string(patch_content)
    except Exception as e:
        st.error(f"PDF 產生失敗：無法解析 Patch 內容。錯誤: {e}")
        return None

    html_content = f"<html><head>{css}</head><body>"
    html_content += f"<h1>Patch Review Report: {patch_name}</h1>"
    
    gen_comment = comments_data.get("general", "No general comments.")
    html_content += f"<h3>General Comments:</h3><div class='gen-comment'>{gen_comment}</div>"
    html_content += "<hr>"
    
    for patched_file in patch:
        html_content += f"<h2>File: {patched_file.path}</h2>"
        # 過濾掉空評論以便 PDF 報告看起來更乾淨
        file_comments = {
            line_no: comment 
            for line_no, comment in comments_data["files"].get(patched_file.path, {}).items() if comment.strip()
        }
        
        html_content += "<table class='diff-table'>"
        for hunk in patched_file:
            for line in hunk:
                text = html.escape(line.value)
                line_type = ""
                
                if line.is_added:
                    line_type = "added"
                    target_line = line.target_line_no
                    source_line = ""
                    prefix = "+"
                elif line.is_removed:
                    line_type = "removed"
                    target_line = ""
                    source_line = line.source_line_no
                    prefix = "-"
                else:
                    line_type = ""
                    target_line = line.target_line_no
                    source_line = line.source_line_no
                    prefix = " "
                
                html_content += f"<tr class='{line_type}'>"
                html_content += f"<td class='line-num'>{source_line}</td>"
                html_content += f"<td class='line-num'>{target_line}</td>"
                html_content += f"<td style='width: 20px;'>{prefix}</td>"
                html_content += f"<td>{text}</td></tr>"

                if (target_line and str(target_line) in file_comments) or \
                   (source_line and str(source_line) in file_comments and line.is_removed):
                    
                    # 判斷是 target line 還是 source line (針對移除行)
                    comment_line_num = str(target_line) if target_line else str(source_line)
                    comment = file_comments[comment_line_num]
                    
                    html_content += f"<tr class='comment-row'>"
                    html_content += f"<td colspan='2'></td>"
                    html_content += f"<td></td>"
                    html_content += f"<td>**Comment on L{comment_line_num}**: {comment}</td></tr>"

        html_content += "</table>"
        
    html_content += "</body></html>"

    pdf_file = BytesIO()
    # 注意：pisa.CreatePDF 會在內部重新載入字型配置，但顯式註冊的字型通常會保留
    pisa_status = pisa.CreatePDF(html_content, dest=pdf_file, encoding='utf-8')
    
    if pisa_status.err:
        st.error(f"PDF 產生錯誤：{pisa_status.err}")
        return None
    return pdf_file.getvalue()


# --- Streamlit 介面邏輯 ---
st.title("🕵️ Local Patch Reviewer (Patch Location Commenting) V14") # 版本號更新

# 設置 Session State
if 'comments' not in st.session_state: st.session_state.comments = {"general": "", "files": {}}
if 'current_path' not in st.session_state: st.session_state.current_path = None
if 'active_comment_key' not in st.session_state: st.session_state.active_comment_key = None
if 'comment_form_key_counter' not in st.session_state: st.session_state.comment_form_key_counter = 0


# 檔案選擇和載入邏輯
if not os.path.exists(PATCH_DIR):
    os.makedirs(PATCH_DIR)
    st.sidebar.warning(f"已建立資料夾: {PATCH_DIR}，請放入 Patch 檔案")

patch_files = get_all_patches(PATCH_DIR)

# --- 新增/更新：Patch 檔案選擇邏輯 ---
current_patch_name = None
current_patch_path = None # 用於儲存評論的 JSON 檔案路徑
patch_content = None

# 1. 檔案上傳器 (優先選項)
uploaded_file = st.sidebar.file_uploader("或上傳 Patch 檔案 (.patch/.diff)", type=['patch', 'diff'])

if uploaded_file is not None:
    patch_content = uploaded_file.read().decode('utf-8')
    current_patch_name = uploaded_file.name
    # 評論檔案儲存路徑：使用 PATCH_DIR + 檔名，以確保上傳的檔案評論也能保留
    current_patch_path = os.path.join(PATCH_DIR, current_patch_name)

# 2. 資料夾選擇 (只有在上傳器沒有檔案時才顯示)
elif patch_files:
    rel_paths = [os.path.relpath(p, PATCH_DIR) for p in patch_files]
    current_patch_hash = hash(tuple(patch_files))
    
    selected_rel_path = st.sidebar.selectbox("或從資料夾選擇 Patch 檔案", rel_paths, key=current_patch_hash)
    current_patch_path = os.path.join(PATCH_DIR, selected_rel_path)
    current_patch_name = selected_rel_path

    # 從硬碟讀取 Patch 內容
    with open(current_patch_path, 'r', encoding='utf-8') as f:
        patch_content = f.read()

# --- 核心邏輯：根據選擇/上傳的檔案設定狀態 ---
if current_patch_path:
    if st.session_state.current_path != current_patch_path:
        st.session_state.comments = load_comments(current_patch_path)
        st.session_state.current_path = current_patch_path
        st.session_state.active_comment_key = None 

    # --- 介面佈局 (頂部) ---
    st.markdown(f"### Reviewing: `{current_patch_name}`")
    
    col1, col2 = st.columns([3, 1])
    
    with col1:
        st.session_state.comments["general"] = st.text_area(
            "整體評論 (General Comment)", 
            value=st.session_state.comments.get("general", ""), 
            height=100
        )
    
    with col2:
        st.markdown("#### Actions")
        # 2. 儲存按鈕 
        if st.button("💾 Save All", type="primary"): 
            
            # **確保捕捉正在編輯的評論 (如果有的話)**
            if st.session_state.active_comment_key:
                # 由於我們只在 Save All 這裡處理，確保評論寫入主結構
                file_path, line_num = st.session_state.active_comment_key.split('::')
                input_key = f"inline_input_{st.session_state.active_comment_key}"
                
                if input_key in st.session_state:
                    current_input_value = st.session_state[input_key] 
                    st.session_state.comments.setdefault("files", {}).setdefault(file_path, {})[line_num] = current_input_value
                    
                st.session_state.active_comment_key = None # 儲存後清除激活狀態
                
            # 寫入檔案 (此處會進行清理並更新 Session State)
            save_comments(current_patch_path, st.session_state.comments)
        
        # 3. PDF 下載按鈕 
        st.markdown("---")
        if st.button("📑 準備 PDF"):
            # 傳遞 patch name, content, data, 和 path
            pdf_data = create_pdf(current_patch_name, patch_content, st.session_state.comments, current_patch_path)
            
            if pdf_data:
                file_name = current_patch_name + ".review.pdf"
                st.download_button(label="⬇️ 下載 PDF 報告", data=pdf_data, file_name=file_name, mime="application/pdf")
            else:
                st.error("PDF 生成失敗，請檢查字型路徑或 ReportLab 權限。")

    st.divider()
    
    # 初始化全局計數器
    global_line_counter = 0

    # --- 4. 點擊評論區塊 (Diff Viewer) ---
    # 只有當 patch_content 存在時才進行渲染
    if patch_content:
        try:
            # 從內容載入 PatchSet
            patch = PatchSet.from_string(patch_content)
        
            # 使用自訂 CSS 隱藏 Streamlit 按鈕的默認樣式，使其看起來像 Line Number
            st.markdown("""
                <style>
                    /* 全域調整 Streamlit 內容字體大小 */
                    html, body, [data-testid="stAppViewContainer"] {
                        font-size: 14px;
                    }
                    
                    /* 樣式化 Line Number Button */
                    div[data-testid*="stHorizontalBlock"] > div:first-child button {
                        /* 將按鈕背景設為透明，邊框和陰影去除 */
                        background-color: transparent !important;
                        border: none !important;
                        box-shadow: none !important;
                        padding: 0 !important;
                        margin: 0 !important;
                        
                        /* 讓它看起來像一個可點擊的標記 */
                        cursor: pointer;
                        font-weight: bold; /* 加粗顯示行號 */
                        display: flex; /* 使用 Flexbox 確保圖釘和文字對齊 */
                        justify-content: flex-end; /* 將內容推到右側 */
                        align-items: center;
                        width: 100%;
                        text-align: right;
                        font-size: 13px;
                        color: #4a90e2 !important; /* 給予點擊顏色 */
                        line-height: 1.2;
                    }
                    
                    /* 移除按鈕 Hover 效果，使用下劃線強調 */
                    div[data-testid*="stHorizontalBlock"] > div:first-child button:hover {
                        text-decoration: underline;
                    }
                    
                    /* 評論框的優化樣式 */
                    .comment-expander-box {
                        background-color: #e8f4f8; /* 淺藍色背景 */
                        border-left: 5px solid #007bff; /* 藍色邊條 */
                        padding: 10px;
                        margin-top: -10px;
                        margin-bottom: 10px;
                        border-radius: 0 5px 5px 0;
                        font-size: 0.875rem;
                    }
                    .comment-expander-box strong {
                        color: #007bff;
                    }
                    
                </style>
            """, unsafe_allow_html=True)

            for patched_file in patch:
                st.markdown(f"### 📄 File: `{patched_file.path}`")
                file_path = patched_file.path

                st.session_state.comments["files"].setdefault(file_path, {})

                # 遍歷 Hunks
                for i, hunk in enumerate(patched_file):
                    st.markdown(f"--- **Hunk @ L{hunk.source_start}** ---")

                    for j, line in enumerate(hunk):
                        
                        # Determine line type and commentability
                        line_num_to_check = None
                        can_comment = False

                        if line.is_added or line.is_context:
                            line_num_display = line.target_line_no
                            line_num_storage = line.target_line_no
                            prefix = "+" if line.is_added else " "
                            color = "green" if line.is_added else "gray"
                            bg = "#e6ffec" if line.is_added else "#f8f9fa"
                            
                            can_comment = True
                            line_num_to_check = str(line_num_storage)
                            
                        elif line.is_removed:
                            line_num_display = line.source_line_no
                            line_num_storage = line.source_line_no
                            prefix = "-"
                            color = "red"
                            bg = "#ffebe9"
                            
                            can_comment = True
                            line_num_to_check = str(line_num_storage)

                        else:
                            continue

                        # Key for JSON storage
                        comment_key_storage = f"{file_path}::{line_num_storage}"

                        # --- 關鍵修復：使用全局計數器確保 Streamlit Key 絕對唯一 ---
                        button_key_unique_id = f"global_btn_{global_line_counter}"
                        global_line_counter += 1
                        # -----------------------------------------------------------

                        is_active = (st.session_state.active_comment_key == comment_key_storage)

                        # 檢查是否有已儲存的評論
                        has_comment = line_num_to_check and line_num_to_check in st.session_state.comments["files"][file_path]

                        # --- 渲染程式碼行 (開始) ---
                        # 保持兩欄，但使用更小的比例來強調程式碼
                        line_col1, line_col2 = st.columns([0.5, 5.5], gap="small")

                        with line_col1: # 顯示行號 (點擊區域/Patch Marker)

                            if can_comment:
                                # 決定按鈕標籤： Line Number + 狀態圖示
                                status_icon = "📌" if has_comment else "➕"
                                button_label = f'{status_icon} {line_num_display:0>4}'
                                
                                st.button(
                                    button_label,
                                    key=button_key_unique_id,
                                    help="點擊以在該位置新增/編輯評論 (即選擇 Patch 位置)",
                                    on_click=set_active_comment_line,
                                    args=(comment_key_storage, file_path, line_num_storage)
                                )
                            else:
                                # 非可評論行，只顯示行號文字
                                # 為了對齊，這裡必須使用與按鈕相同的 line-height
                                st.markdown(f'<div style="background-color: {bg}; padding: 2px 0; font-family: monospace; color: {color}; text-align: right; font-size: 13px; line-height: 1.2;">{line_num_display:0>4}</div>', unsafe_allow_html=True)

                        with line_col2: # 顯示程式碼
                            line_content = f'{prefix} {html.escape(line.value)}'
                            style = f"background-color: {bg}; padding: 2px 5px; font-family: monospace; color: {color}; font-size: 0.8rem; white-space: pre;"
                            if is_active:
                                 style += "border: 1px solid #007bff; border-left: none;" # 高亮激活行
                            st.markdown(f'<div style="{style}">{line_content}</div>', unsafe_allow_html=True)

                        # --- 渲染 INLINE 評論區 (關鍵位置) ---
                        if is_active:

                            # 顯示評論輸入框
                            # 由於 Streamlit Expander 在 RERUN 後會收起，我們手動將其展開
                            with st.expander(f"**📍 您選擇的 Patch 位置評論 Line {line_num_storage}**", expanded=True):
                                
                                active_file_path, active_line_num = st.session_state.active_comment_key.split('::')
                                comment_input_key = f"inline_input_{comment_key_storage}"

                                # 使用唯一的 Form Key (確保只有一個 form 被處理)
                                with st.form(key=f'inline_form_{button_key_unique_id}_{st.session_state.comment_form_key_counter}'):

                                    st.text_area(
                                        "輸入您的評論：",
                                        key=comment_input_key,
                                        height=100,
                                        label_visibility="collapsed"
                                    )

                                    col_submit, col_cancel = st.columns([3, 8])

                                    with col_submit:
                                        # 儲存並關閉的動作
                                        if st.form_submit_button("✅ 儲存此 Patch 評論", type="primary"):
                                            new_comment = st.session_state[comment_input_key]

                                            # 寫入主結構
                                            st.session_state.comments["files"][active_file_path][active_line_num] = new_comment

                                            # 寫入檔案並更新 Session State
                                            save_comments(current_patch_path, st.session_state.comments)

                                            st.session_state.active_comment_key = None # 關閉評論框
                                            st.rerun()

                                    with col_cancel:
                                        # 取消並關閉的動作 (不保存 input 的內容)
                                        if st.form_submit_button("❌ 取消/關閉"):
                                            st.session_state.active_comment_key = None
                                            st.rerun()

                        # ***新增功能***：如果該行有評論且輸入框沒有開啟，則直接顯示評論
                        elif has_comment:
                            saved_comment = st.session_state.comments["files"][file_path][line_num_to_check]
                            st.markdown(f"""
                                <div class='comment-expander-box'>
                                    <strong>📌 已儲存 Patch 評論:</strong> {html.escape(saved_comment)}
                                </div>
                            """, unsafe_allow_html=True)

        except Exception as e:
            st.error(f"解析 Patch 內容失敗: {e}")

else:
    st.info("請上傳 Patch 檔案，或將其放置於 `./patches` 資料夾中。")

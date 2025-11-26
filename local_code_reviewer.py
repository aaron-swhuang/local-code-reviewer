import streamlit as st
import os
import json
from unidiff import PatchSet
import glob
from xhtml2pdf import pisa
from io import BytesIO
import platform
import html
import uuid # 導入 UUID 庫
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
    V20: 處理包含 Hunk 索引的 Key
    """
    comment_path = patch_path + COMMENT_EXT

    # --- 新增：清理空評論邏輯 ---
    cleaned_comments_data = comments_data.copy()

    # 清理行級空評論 (使用 unique_comment_key 作為鍵)
    for file_path in list(cleaned_comments_data.get("files", {}).keys()):
        # 僅保留 comment.strip() 不為空的評論
        cleaned_comments_data["files"][file_path] = {
            unique_key: comment
            for unique_key, comment in cleaned_comments_data["files"][file_path].items() if comment.strip()
        }
        # 如果該檔案內沒有任何評論了，移除該檔案的鍵
        if not cleaned_comments_data["files"][file_path]:
            del cleaned_comments_data["files"][file_path]

    # 清理整體空評論
    if not cleaned_comments_data.get("general", "").strip():
        cleaned_comments_data["general"] = ""

    # 寫入檔案
    with open(comment_path, 'w', encoding='utf-8') as f:
        json.dump(cleaned_comments_data, f, indent=4, ensure_ascii=False)
    st.success(f"評論已儲存: {comment_path}")

    # **重要**: 更新 session state，使其與剛才儲存的內容一致
    st.session_state.comments = cleaned_comments_data


# --- 獨立的評論點擊處理函式 ---
# V20: 接受 unique_comment_key (e.g., 'hunk_0::line_2610') 和 file_path
def set_active_comment_line(unique_comment_key, file_path):
    """設置當前活躍的評論行，並載入舊值到輸入框。"""

    # full_storage_key: 這是 Streamlit Session State 中用於識別 'active' 狀態的 Key
    full_storage_key = f"{file_path}::{unique_comment_key}"

    # 如果點擊的是當前活躍的行，則取消激活
    if st.session_state.active_comment_key == full_storage_key:
        st.session_state.active_comment_key = None
        st.session_state.active_key_uuid = None
        st.session_state.active_comment_text = ""
        st.rerun()
        return

    # --- 激活路徑 ---
    st.session_state.active_comment_key = full_storage_key
    # 每次激活都生成一個全新的 UUID (防止 Streamlit 內部 Key 衝突)
    st.session_state.active_key_uuid = str(uuid.uuid4())

    # 載入現有評論到專門的 state 變量
    st.session_state.comments.setdefault("files", {}).setdefault(file_path, {})
    # 使用 unique_comment_key (e.g., 'hunk_0::line_2610') 查詢現有評論
    existing_comment = st.session_state.comments["files"][file_path].get(unique_comment_key, "")

    st.session_state.active_comment_text = existing_comment

    # 觸發 Rerun 以顯示/更新評論輸入框
    st.rerun()

# --- 獨立的評論保存回調函數 ---
def save_inline_comment():
    """Callback function to save the active comment from active_comment_text."""
    if not st.session_state.active_comment_key:
        return

    new_comment = st.session_state.active_comment_text # Direct access

    # V20: 解析複雜 Key: "file_path::hunk_x::line_y"
    try:
        parts = st.session_state.active_comment_key.split('::')
        file_path = parts[0]
        # unique_comment_key 是 JSON 中實際儲存的鍵: "hunk_x::line_y"
        unique_comment_key = f"{parts[1]}::{parts[2]}"
    except Exception as e:
        st.error(f"儲存評論時解析 Key 失敗: {st.session_state.active_comment_key}. 錯誤: {e}")
        return

    # 寫入主結構
    st.session_state.comments.setdefault("files", {}).setdefault(file_path, {})[unique_comment_key] = new_comment

    # 寫入檔案並更新 Session State
    save_comments(st.session_state.current_path, st.session_state.comments)

    # Reset active state and rerun
    st.session_state.active_comment_key = None
    st.session_state.active_key_uuid = None
    st.session_state.active_comment_text = ""
    st.rerun()

# --- 獨立的評論取消回調函數 ---
def cancel_inline_comment():
    """Callback function to cancel and close the comment box."""
    st.session_state.active_comment_key = None
    st.session_state.active_key_uuid = None
    st.session_state.active_comment_text = ""
    st.rerun()


# --- PDF 函式 ---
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
            "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.tc",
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

        /* 使用註冊的字型名稱 */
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
        # V20: 獲取檔案的所有評論 (鍵是 'hunk_x::line_y')
        file_comments_map = comments_data["files"].get(patched_file.path, {})

        html_content += "<table class='diff-table'>"
        for i, hunk in enumerate(patched_file):
            for line in hunk:
                text = html.escape(line.value)
                line_type = ""

                target_line = ""
                source_line = ""
                comment_line_num = None # 這是 PDF 中顯示的行號
                comment_to_display = None

                if line.is_added:
                    line_type = "added"
                    target_line = line.target_line_no
                    prefix = "+"
                    comment_line_num = str(target_line)
                elif line.is_removed:
                    line_type = "removed"
                    source_line = line.source_line_no
                    prefix = "-"
                    comment_line_num = str(source_line)
                elif line.is_context:
                    target_line = line.target_line_no
                    source_line = line.source_line_no
                    prefix = " "

                html_content += f"<tr class='{line_type}'>"
                html_content += f"<td class='line-num'>{source_line}</td>"
                html_content += f"<td class='line-num'>{target_line}</td>"
                html_content += f"<td style='width: 20px;'>{prefix}</td>"
                html_content += f"<td>{text}</td></tr>"

                # V20: 檢查該行是否對應到任何評論 (即使行號相同，hunk index 也不同)
                # 這裡我們需要精確地檢查當前 Hunk/Line 是否有評論
                if comment_line_num:
                    unique_comment_key = f"hunk_{i}::line_{comment_line_num}"
                    if unique_comment_key in file_comments_map:
                        comment_to_display = file_comments_map[unique_comment_key]

                if comment_to_display:
                    html_content += f"<tr class='comment-row'>"
                    html_content += f"<td colspan='2'></td>"
                    html_content += f"<td></td>"
                    # 在 PDF 報告中顯示完整的 Line/Hunk 資訊
                    html_content += f"<td>**Comment on Hunk {i} / L{comment_line_num}**: {comment_to_display}</td></tr>"

        html_content += "</table>"

    html_content += "</body></html>"

    pdf_file = BytesIO()
    pisa_status = pisa.CreatePDF(html_content, dest=pdf_file, encoding='utf-8')

    if pisa_status.err:
        st.error(f"PDF 產生錯誤：{pisa_status.err}")
        return None
    return pdf_file.getvalue()


# --- Streamlit 介面邏輯 ---
st.title("🕵️ Local Patch Reviewer (Patch Location Commenting) V22 (Spacing Fixed)")

# 設置 Session State
if 'comments' not in st.session_state: st.session_state.comments = {"general": "", "files": {}}
if 'current_path' not in st.session_state: st.session_state.current_path = None
# active_comment_key: 儲存 'file_path::hunk_x::line_y'
if 'active_comment_key' not in st.session_state: st.session_state.active_comment_key = None
if 'active_key_uuid' not in st.session_state: st.session_state.active_key_uuid = None
if 'active_comment_text' not in st.session_state: st.session_state.active_comment_text = ""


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
        st.session_state.active_key_uuid = None
        st.session_state.active_comment_text = ""

    # --- 介面佈局 (頂部) ---
    st.markdown(f"### Reviewing: `{current_patch_name}`")

    col1, col2 = st.columns([3, 1])

    with col1:
        # 使用一個絕對不會衝突的 Key 來儲存整體評論
        st.session_state.comments["general"] = st.text_area(
            "整體評論 (General Comment)",
            value=st.session_state.comments.get("general", ""),
            height=100,
            key="general_comment_input"
        )

    with col2:
        st.markdown("#### Actions")
        # 2. 儲存按鈕
        if st.button("💾 Save All", type="primary"):

            save_successful = True # V21: 追蹤儲存是否成功 (用於替代全局 return)

            # **確保捕捉正在編輯的評論 (如果有的話)**
            if st.session_state.active_comment_key:

                if st.session_state.active_comment_text.strip():
                    current_input_value = st.session_state.active_comment_text

                    # V20: 解析複雜 Key: "file_path::hunk_x::line_y"
                    try:
                        parts = st.session_state.active_comment_key.split('::')
                        file_path_to_save = parts[0]
                        unique_comment_key = f"{parts[1]}::{parts[2]}"
                    except Exception as e:
                        # V21: 移除 return，設置旗標為 False
                        st.error(f"儲存時解析 Key 失敗，評論可能未保存: {e}")
                        save_successful = False

                    if save_successful:
                        st.session_state.comments.setdefault("files", {}).setdefault(file_path_to_save, {})[unique_comment_key] = current_input_value

                if save_successful:
                    # 只有成功解析並保存後，才清理激活狀態
                    st.session_state.active_comment_key = None
                    st.session_state.active_key_uuid = None
                    st.session_state.active_comment_text = ""

            # 寫入檔案 (此處會進行清理並更新 Session State)
            if save_successful:
                save_comments(current_patch_path, st.session_state.comments)

        # 3. PDF 下載按鈕
        st.markdown("---")
        if st.button("📑 準備 PDF"):
            pdf_data = create_pdf(current_patch_name, patch_content, st.session_state.comments, current_patch_path)

            if pdf_data:
                file_name = current_patch_name + ".review.pdf"
                st.download_button(label="⬇️ 下載 PDF 報告", data=pdf_data, file_name=file_name, mime="application/pdf")
            else:
                st.error("PDF 生成失敗，請檢查 ReportLab 字型配置。")

    st.divider()

    # 初始化全局計數器
    global_line_counter = 0

    # --- 4. 點擊評論區塊 (Diff Viewer) ---
    if patch_content:
        try:
            patch = PatchSet.from_string(patch_content)

            # 使用自訂 CSS 隱藏 Streamlit 按鈕的默認樣式，使其看起來像 Line Number
            st.markdown("""
                <style>
                    /* 全域調整 Streamlit 內容字體大小 */
                    html, body, [data-testid="stAppViewContainer"] {
                        font-size: 14px;
                    }

                    /* V22 FIX: 移除 st.columns 產生的垂直間距，讓行緊密排列 */
                    div[data-testid="stHorizontalBlock"] {
                        margin-top: -8px; /* 負上邊距 */
                        margin-bottom: -8px; /* 負下邊距 */
                        padding: 0;
                    }
                    /* 確保按鈕和程式碼的 DIV 內部沒有多餘空間 */
                    div[data-testid*="stMarkdownContainer"] {
                        margin: 0 !important;
                        padding: 0 !important;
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
                        font-weight: bold;
                        display: flex;
                        justify-content: flex-end;
                        align-items: center;
                        width: 100%;
                        text-align: right;
                        font-size: 13px;
                        color: #4a90e2 !important;
                        line-height: 1.2;
                    }

                    /* 移除按鈕 Hover 效果，使用下劃線強調 */
                    div[data-testid*="stHorizontalBlock"] > div:first-child button:hover {
                        text-decoration: underline;
                    }

                    /* 評論框的優化樣式 */
                    .comment-expander-box {
                        background-color: #e8f4f8;
                        border-left: 5px solid #007bff;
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
                for i, hunk in enumerate(patched_file): # i 是 Hunk 索引
                    st.markdown(f"--- **Hunk {i} @ L{hunk.source_start}** ---")

                    for j, line in enumerate(hunk):

                        line_num_storage = None
                        can_comment = False

                        if line.is_added or line.is_context:
                            line_num_display = line.target_line_no
                            line_num_storage = line.target_line_no
                            prefix = "+" if line.is_added else " "
                            color = "green" if line.is_added else "gray"
                            bg = "#e6ffec" if line.is_added else "#f8f9fa"
                            can_comment = True

                        elif line.is_removed:
                            line_num_display = line.source_line_no
                            line_num_storage = line.source_line_no
                            prefix = "-"
                            color = "red"
                            bg = "#ffebe9"
                            can_comment = True

                        else:
                            continue

                        # V20: JSON 儲存和 Streamlit 活躍狀態使用的唯一 Key
                        # 格式: 'hunk_x::line_y'
                        unique_comment_key = f"hunk_{i}::line_{line_num_storage}"
                        # Streamlit Session State 中用於比較是否活躍的 Key: 'file_path::hunk_x::line_y'
                        full_storage_key_for_check = f"{file_path}::{unique_comment_key}"

                        # 使用全局計數器確保按鈕 Key 絕對唯一
                        button_key_unique_id = f"global_btn_{global_line_counter}"
                        global_line_counter += 1

                        is_active = (st.session_state.active_comment_key == full_storage_key_for_check)

                        # 檢查是否有已儲存的評論 (使用 unique_comment_key 查詢)
                        has_comment = unique_comment_key in st.session_state.comments["files"][file_path]

                        # --- 渲染程式碼行 (開始) ---
                        # 這是導致間距的元件
                        line_col1, line_col2 = st.columns([0.5, 5.5], gap="small")

                        with line_col1: # 顯示行號 (點擊區域/Patch Marker)

                            if can_comment:
                                # 決定按鈕標籤： Line Number + 狀態圖示
                                status_icon = "📌" if has_comment else "➕"
                                button_label = f'{status_icon} {line_num_display:0>4}'

                                st.button(
                                    button_label,
                                    key=button_key_unique_id,
                                    help=f"點擊以在 Hunk {i} / L{line_num_display} 處新增/編輯評論",
                                    on_click=set_active_comment_line,
                                    args=(unique_comment_key, file_path) # 傳遞唯一 Key 部分和 file_path
                                )
                            else:
                                # 非可評論行，只顯示行號文字
                                st.markdown(f'<div style="background-color: {bg}; padding: 2px 0; font-family: monospace; color: {color}; text-align: right; font-size: 13px; line-height: 1.2;">{line_num_display:0>4}</div>', unsafe_allow_html=True)

                        with line_col2: # 顯示程式碼
                            line_content = f'{prefix} {html.escape(line.value)}'
                            # V22: 確保內容 DIV 內部 padding/margin 最小化
                            style = f"background-color: {bg}; padding: 2px 5px; font-family: monospace; color: {color}; font-size: 0.8rem; white-space: pre;"
                            if is_active:
                                 style += "border: 1px solid #007bff; border-left: none;"
                            st.markdown(f'<div style="{style}">{line_content}</div>', unsafe_allow_html=True)

                        # --- 渲染 INLINE 評論區 ---
                        if is_active and st.session_state.active_key_uuid:

                            with st.expander(f"**📍 您選擇的 Patch 位置評論 Hunk {i} / Line {line_num_storage}**", expanded=True):

                                active_uuid = st.session_state.active_key_uuid

                                # 【輸入框 Key】：使用 UUID 確保 Key 絕對唯一
                                comment_input_key = f"ACTIVE_INPUT_BOX_FINAL_{full_storage_key_for_check}_{active_uuid}"

                                # 1. 渲染 text_area
                                new_comment_value = st.text_area(
                                    "輸入您的評論：",
                                    key=comment_input_key,
                                    value=st.session_state.active_comment_text,
                                    height=100,
                                    label_visibility="collapsed"
                                )

                                # 2. 將 text_area 的當前內容同步回獨立的狀態變數
                                st.session_state.active_comment_text = new_comment_value


                                # 3. 渲染按鈕
                                col_submit, col_cancel = st.columns([3, 8])

                                with col_submit:
                                    st.button(
                                        "✅ 儲存此 Patch 評論",
                                        type="primary",
                                        on_click=save_inline_comment,
                                        key=f"inline_save_{active_uuid}"
                                    )

                                with col_cancel:
                                    st.button(
                                        "❌ 取消/關閉",
                                        on_click=cancel_inline_comment,
                                        key=f"inline_cancel_{active_uuid}"
                                    )

                        # ***新增功能***：如果該行有評論且輸入框沒有開啟，則直接顯示評論
                        elif has_comment:
                            saved_comment = st.session_state.comments["files"][file_path][unique_comment_key]
                            st.markdown(f"""
                                <div class='comment-expander-box'>
                                    <strong>📌 已儲存 Patch 評論 (Hunk {i}):</strong> {html.escape(saved_comment)}
                                </div>
                            """, unsafe_allow_html=True)

        except Exception as e:
            st.error(f"解析 Patch 內容失敗: {e}")

else:
    st.info("請上傳 Patch 檔案，或將其放置於 `./patches` 資料夾中。")

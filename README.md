# Local Code Reviewer

A local Streamlit application for reviewing `.patch` and `.diff` files with inline commenting and PDF export capabilities.

> 🤖 **Note**: This application was developed with the assistance of AI.

## Prerequisites

- Python 3.8 or higher

## Setup & Installation

It is recommended to use a virtual environment to manage dependencies.

### 1. Create a Virtual Environment

**Windows (PowerShell):**
```powershell
# Create the virtual environment named 'venv'
python -m venv venv

# Activate the virtual environment
.\venv\Scripts\Activate.ps1
```
*Note: If you encounter a permission error, you may need to run `Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser`.*

**Windows (Command Prompt):**
```cmd
python -m venv venv
.\venv\Scripts\activate.bat
```

**macOS / Linux:**
```bash
python3 -m venv venv
source venv/bin/activate
```

### 2. Install Dependencies

Once the virtual environment is activated, install the required packages using `requirements.txt`:

```bash
pip install -r requirements.txt
```

**Dependencies:**
- `streamlit`: The web application framework.
- `unidiff`: For parsing patch files.
- `xhtml2pdf`: For generating PDF reports.
- `reportlab`: For advanced PDF generation and font handling.

## Usage

1.  **Prepare Patches**: Place your `.patch` or `.diff` files in the `patches` directory (the app will create it if it doesn't exist).
2.  **Run the App**:
    ```bash
    streamlit run local_code_reviewer.py
    ```
3.  **Access**: The app will open in your default web browser (usually at `http://localhost:8501`).

## Features

-   **Auto-detection**: Automatically finds patch files in `./patches`.
-   **Inline Comments**: Click on any line number to add a comment.
-   **Save Progress**: Comments are saved to `.comments.json` files.
-   **PDF Export**: Generate a PDF report of your review.

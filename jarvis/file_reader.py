"""File reading utilities for PDF, images, code files."""
import os
import mimetypes
import logging
from pathlib import Path
from typing import Optional, Tuple, List

logger = logging.getLogger(__name__)

# Maximum characters to include in context (roughly 15k tokens)
MAX_CONTEXT_CHARS = 50000

# Code file extensions
CODE_EXTENSIONS = {
    '.py', '.js', '.ts', '.jsx', '.tsx', '.json', '.md', '.txt', '.yaml', '.yml',
    '.html', '.htm', '.css', '.scss', '.sass', '.sh', '.bash', '.zsh', '.fish',
    '.rs', '.go', '.java', '.kt', '.cpp', '.cc', '.cxx', '.c', '.h', '.hpp',
    '.cs', '.fs', '.vb', '.swift', '.m', '.mm', '.pl', '.pm', '.rb', '.rake',
    '.php', '.phtml', '.lua', '.r', '.R', '.jl', '.ex', '.exs', '.erl', '.hrl',
    '.sql', '.graphql', '.gql', '.proto', '.thrift', '.avsc', '.toml', '.ini',
    '.cfg', '.conf', '.properties', '.env', '.dockerfile', '.dockerignore',
    '.gitignore', '.gitattributes', '.editorconfig', '.eslintrc', '.prettierrc'
}

def detect_file_type(file_path: str) -> str:
    """Return 'pdf', 'image', 'code', 'text', or 'unknown'."""
    path = Path(file_path)
    ext = path.suffix.lower()
    
    if ext == '.pdf':
        return 'pdf'
    
    mime, _ = mimetypes.guess_type(file_path)
    if mime and mime.startswith('image/'):
        return 'image'
    
    if ext in CODE_EXTENSIONS:
        return 'code'
    
    if mime and mime.startswith('text/'):
        return 'text'
    
    # Check if it's a code file by extension even if mime doesn't match
    if ext and any(ext == code_ext for code_ext in CODE_EXTENSIONS):
        return 'code'
    
    return 'unknown'

def read_pdf(file_path: str, max_chars: int = MAX_CONTEXT_CHARS) -> str:
    """Extract text from PDF using pdfplumber."""
    try:
        import pdfplumber
    except ImportError:
        return "[PDF reading unavailable: pdfplumber not installed]"
    
    text_parts = []
    try:
        with pdfplumber.open(file_path) as pdf:
            for i, page in enumerate(pdf.pages):
                page_text = page.extract_text()
                if page_text:
                    text_parts.append(f"--- Page {i+1} ---\n{page_text}")
                if sum(len(t) for t in text_parts) > max_chars:
                    break
    except Exception as e:
        logger.error(f"PDF extraction error for {file_path}: {e}")
        return f"[PDF extraction error: {e}]"
    
    result = "\n\n".join(text_parts)
    if len(result) > max_chars:
        result = result[:max_chars] + f"\n\n[Truncated - file exceeds {max_chars} chars]"
    return result

def read_code(file_path: str, max_chars: int = MAX_CONTEXT_CHARS) -> str:
    """Read code/text file with encoding fallback."""
    encodings = ['utf-8', 'utf-16', 'latin-1', 'cp1252']
    
    for enc in encodings:
        try:
            with open(file_path, 'r', encoding=enc) as f:
                content = f.read()
                if len(content) > max_chars:
                    content = content[:max_chars] + f"\n\n[Truncated - file exceeds {max_chars} chars]"
                return content
        except UnicodeDecodeError:
            continue
        except Exception as e:
            logger.error(f"Error reading {file_path} with {enc}: {e}")
            continue
    
    raise ValueError(f"Could not decode {file_path} with any supported encoding")

def read_image_ocr(file_path: str) -> str:
    """Extract text from image using Tesseract OCR."""
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        return "[OCR unavailable: pytesseract or Pillow not installed]"
    
    try:
        img = Image.open(file_path)
        # Convert to RGB if needed (e.g., PNG with transparency)
        if img.mode in ('RGBA', 'LA', 'P'):
            background = Image.new('RGB', img.size, (255, 255, 255))
            if img.mode == 'P':
                img = img.convert('RGBA')
            background.paste(img, mask=img.split()[-1] if img.mode in ('RGBA', 'LA') else None)
            img = background
        elif img.mode != 'RGB':
            img = img.convert('RGB')
        
        text = pytesseract.image_to_string(img)
        return text.strip()
    except Exception as e:
        logger.error(f"OCR error for {file_path}: {e}")
        return f"[OCR error: {e}]"

def read_file(file_path: str) -> Tuple[str, str]:
    """
    Main entry point. Returns (content, file_type).
    Raises FileNotFoundError, ValueError for unsupported types.
    """
    path = Path(file_path).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")
    
    if not path.is_file():
        raise ValueError(f"Path is not a file: {file_path}")
    
    ftype = detect_file_type(str(path))
    
    if ftype == 'pdf':
        return read_pdf(str(path)), 'pdf'
    elif ftype == 'image':
        return read_image_ocr(str(path)), 'image'
    elif ftype in ('code', 'text'):
        return read_code(str(path)), ftype
    else:
        raise ValueError(f"Unsupported file type: {ftype} (extension: {path.suffix})")

def read_multiple_files(file_paths: List[str]) -> List[Tuple[str, str, str]]:
    """Read multiple files. Returns list of (file_path, content, file_type)."""
    results = []
    for fp in file_paths:
        try:
            content, ftype = read_file(fp)
            results.append((fp, content, ftype))
        except Exception as e:
            logger.error(f"Error reading {fp}: {e}")
            results.append((fp, f"[Error: {e}]", "error"))
    return results

from flask import Flask, request, jsonify
from playwright.sync_api import sync_playwright
import re
import time
import threading

app = Flask(__name__)

# Global lock to prevent crashes
lock = threading.Lock()
browser_instance = None

def init_browser():
    global browser_instance
    if browser_instance is None:
        with sync_playwright() as p:
            browser_instance = p.chromium.launch(
                headless=True,
                args=['--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage']
            )
    return browser_instance

def extract_revenue(html_content):
    if not html_content:
        return ""
    text = re.sub(r'<[^>]+>', ' ', html_content)
    text = re.sub(r'\s+', ' ', text)
    patterns = [
        r'(?:annual\s+)?revenue(?:\s+of)?\s*[:\-]?\s*(\$[\d,.]+\s*(?:million|billion|thousand|[mbkMBK])\b)',
        r'(?:annual\s+)?revenue.{0,150}?\b(\$[\d,.]+\s*(?:million|billion|thousand|[mbkMBK])\b)',
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return match.group(1).strip()
    fallback = re.search(r'\$\s*[\d,.]+\s*(?:million|billion|thousand|[mbkMBK])\b', text, re.IGNORECASE)
    if fallback:
        return fallback.group(0).strip()
    return ""

def extract_company_website(html_content):
    if not html_content:
        return ""
    text = re.sub(r'<[^>]+>', ' ', html_content)
    patterns = [
        r'(?:company\s+)?website\s*[:\-]?\s*\[?(https?://[^\s\)"]+)',
        r'(?:company\s+)?website\s*[:\-]?\s*\[?(?:(?:www\.)?([a-z0-9.-]+\.[a-z]{2,}))',
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            domain = match.group(1) if match.lastindex > 1 else match.group(0)
            domain = re.sub(r'[),.;]+$', '', domain)
            domain = re.sub(r'^https?://', '', domain, flags=re.IGNORECASE)
            domain = re.sub(r'^www\.', '', domain, flags=re.IGNORECASE)
            domain = domain.split('/')[0]
            if re.match(r'^[a-z0-9.-]+\.[a-z]{2,}$', domain, re.IGNORECASE):
                return "www." + domain
    return ""

@app.route('/scrape', methods=['GET'])
def scrape():
    domain = request.args.get('domain', '').strip()
    if not domain:
        return jsonify({"error": "No domain provided"}), 400

    with lock:
        try:
            browser = init_browser()
            with browser.new_context(
                user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
                viewport={'width': 1920, 'height': 1080}
            ) as context:
                page = context.new_page()
                
                # Step 1: Search Google
                search_url = f"https://www.google.com/search?q={domain}+site:zoominfo.com/c/&num=10"
                page.goto(search_url, wait_until='networkidle', timeout=30000)
                time.sleep(3)
                
                google_html = page.content()
                zoominfo_pattern = r'https?://(?:www\.)?zoominfo\.com/c/[^\s"\'<>]+'
                urls = re.findall(zoominfo_pattern, google_html)
                
                seen = set()
                unique_urls = []
                for url in urls:
                    clean_url = re.sub(r'[<>"\']', '', url).strip()
                    if clean_url and '/c/' in clean_url and clean_url not in seen:
                        seen.add(clean_url)
                        unique_urls.append(clean_url)
                
                if not unique_urls:
                    return jsonify({"revenue": "", "website": "", "status": "ZoomInfo profile not found"})

                # Step 2: Scrape ZoomInfo
                zoom_url = unique_urls[0]
                page.goto(zoom_url, wait_until='networkidle', timeout=30000)
                time.sleep(5)
                
                page_text = page.inner_text('body') if page.locator('body').count() > 0 else ""
                if any(kw in page_text.lower() for kw in ['sign up', 'create account', 'register', 'free trial', 'login']):
                    return jsonify({"revenue": "", "website": "", "status": "ZoomInfo profile found but behind paywall"})

                zoom_html = page.content()
                revenue = extract_revenue(zoom_html)
                company_website = extract_company_website(zoom_html)
                
                if revenue:
                    return jsonify({
                        "revenue": revenue,
                        "website": company_website if company_website else "Not found",
                        "status": "Found"
                    })
                else:
                    return jsonify({
                        "revenue": "",
                        "website": company_website if company_website else "Not found",
                        "status": "Revenue not found on ZoomInfo"
                    })
                    
        except Exception as e:
            return jsonify({"revenue": "", "website": "", "status": f"Error: {str(e)}"}), 500

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=10000) # Render uses port 10000

from flask import Flask, request, jsonify
from playwright.sync_api import sync_playwright
from urllib.parse import quote_plus, urlparse
import re
import os

app = Flask(__name__)


def extract_revenue(html_content):
    if not html_content:
        return ""

    text = re.sub(r'<[^>]+>', ' ', html_content)
    text = re.sub(r'\s+', ' ', text)

    patterns = [
        r'(?:annual\s+)?revenue(?:\s+of)?\s*[:\-]?\s*(\$[\d,.]+\s*(?:million|billion|thousand|[mbk])\b)',
        r'(?:annual\s+)?revenue.{0,150}?\b(\$[\d,.]+\s*(?:million|billion|thousand|[mbk])\b)',
    ]

    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return match.group(1).strip()

    return ""


def extract_company_website(html_content):
    if not html_content:
        return ""

    text = re.sub(r'<[^>]+>', ' ', html_content)

    patterns = [
        r'(?:company\s+)?website\s*[:\-]?\s*\[?(https?://[^\s\)"]+)',
        r'(?:company\s+)?website\s*[:\-]?\s*\[?(www\.[a-z0-9.-]+\.[a-z]{2,})',
    ]

    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)

        if match:
            domain = match.group(1)
            domain = re.sub(r'[),.;]+$', '', domain)

            parsed = urlparse(
                domain if domain.startswith("http") else "https://" + domain
            )

            hostname = (parsed.hostname or "").lower()

            if re.match(r'^[a-z0-9.-]+\.[a-z]{2,}$', hostname):
                return "www." + hostname.removeprefix("www.")

    return ""


@app.route('/', methods=['GET'])
def home():
    return jsonify({
        "status": "Online",
        "service": "Company Revenue Lookup API",
        "version": "2.0"
    })


@app.route('/scrape', methods=['GET'])
def scrape():

    domain = request.args.get('domain', '').strip().lower()

    if not re.match(
        r'^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$',
        domain
    ):
        return jsonify({
            "error": "Invalid or missing domain"
        }), 400

    try:
        with sync_playwright() as p:

            browser = p.chromium.launch(
                headless=True,
                args=[
                    '--no-sandbox',
                    '--disable-setuid-sandbox',
                    '--disable-dev-shm-usage'
                ]
            )

            try:
                context = browser.new_context(
                    user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36',
                    viewport={'width': 1920, 'height': 1080}
                )

                page = context.new_page()

                query = quote_plus(
                    f"{domain} site:zoominfo.com/c/"
                )

                search_url = (
                    f"https://www.google.com/search?q={query}&num=10"
                )

                print("SEARCHING:", search_url)

                page.goto(
                    search_url,
                    wait_until='domcontentloaded',
                    timeout=30000
                )

                page.wait_for_timeout(3000)

                # DIAGNOSTIC INFORMATION
                print("GOOGLE PAGE TITLE:", page.title())

                page_text = page.locator('body').inner_text()

                print("GOOGLE PAGE TEXT:", page_text[:3000])

                urls = page.locator(
                    'a[href*="zoominfo.com/c/"]'
                ).evaluate_all(
                    "(elements) => elements.map(e => e.href)"
                )

                unique_urls = []

                for url in urls:
                    if (
                        'zoominfo.com/c/' in url
                        and url not in unique_urls
                    ):
                        unique_urls.append(url)

                print("ZOOMINFO URLS FOUND:", unique_urls)

                if not unique_urls:

                    return jsonify({
                        "revenue": "",
                        "website": "",
                        "status": "ZoomInfo profile not found"
                    })

                page.goto(
                    unique_urls[0],
                    wait_until='domcontentloaded',
                    timeout=30000
                )

                page_text = page.locator('body').inner_text(
                    timeout=15000
                )

                if any(
                    keyword in page_text.lower()
                    for keyword in [
                        'sign up',
                        'create account',
                        'free trial',
                        'login'
                    ]
                ):

                    return jsonify({
                        "revenue": "",
                        "website": "",
                        "status": "ZoomInfo profile found but behind paywall"
                    })

                html = page.content()

                revenue = extract_revenue(html)
                company_website = extract_company_website(html)

                if revenue:
                    status = "Found"
                else:
                    status = "Revenue not found on ZoomInfo"

                return jsonify({
                    "revenue": revenue,
                    "website": company_website or "Not found",
                    "status": status
                })

            finally:
                browser.close()

    except Exception as e:

        app.logger.exception("Revenue lookup failed")

        return jsonify({
            "revenue": "",
            "website": "",
            "status": "Error: " + str(e)
        }), 500


if __name__ == '__main__':

    app.run(
        host='0.0.0.0',
        port=int(os.environ.get('PORT', 10000))
    )

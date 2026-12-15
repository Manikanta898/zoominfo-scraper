
from flask import Flask, request, jsonify
from playwright.sync_api import sync_playwright
from urllib.parse import quote_plus, urlparse, parse_qs
import re
import os

app = Flask(__name__)


def extract_revenue(html):
    if not html:
        return ""

    text = re.sub(r'<[^>]+>', ' ', html)
    text = re.sub(r'\s+', ' ', text)

    patterns = [
        r'(?:annual\s+)?revenue(?:\s+of)?\s*[:\-]?\s*(\$[\d,.]+\s*(?:million|billion|thousand|[mbk])\b)',
        r'(?:annual\s+)?revenue.{0,150}?\b(\$[\d,.]+\s*(?:million|billion|thousand|[mbk])\b)',
    ]

    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            return match.group(1).strip()

    return ""


def extract_website(html):
    if not html:
        return ""

    text = re.sub(r'<[^>]+>', ' ', html)

    patterns = [
        r'(?:company\s+)?website\s*[:\-]?\s*\[?(https?://[^\s\)"]+)',
        r'(?:company\s+)?website\s*[:\-]?\s*\[?(www\.[a-z0-9.-]+\.[a-z]{2,})',
    ]

    for pattern in patterns:
        match = re.search(pattern, text, re.I)

        if match:
            value = match.group(1).rstrip("),.;")
            hostname = urlparse(
                value if value.startswith("http") else "https://" + value
            ).hostname

            if hostname:
                return "www." + hostname.removeprefix("www.")

    return ""


def normalize_result_url(url):
    if not url:
        return ""

    if url.startswith("/url?"):
        query = parse_qs(urlparse(url).query)
        url = query.get("q", query.get("url", [""]))[0]

    parsed = urlparse(url)

    if parsed.hostname and (
        parsed.hostname == "zoominfo.com"
        or parsed.hostname.endswith(".zoominfo.com")
    ):
        if "/c/" in parsed.path:
            return url

    return ""


@app.route("/")
def home():
    return jsonify({
        "status": "Online",
        "service": "Company Revenue Lookup API",
        "version": "3.0"
    })


@app.route("/scrape")
def scrape():

    domain = request.args.get("domain", "").strip().lower()

    if not re.match(
        r'^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$',
        domain
    ):
        return jsonify({"error": "Invalid domain"}), 400

    try:
        with sync_playwright() as p:

            browser = p.chromium.launch(
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                    "--disable-dev-shm-usage"
                ]
            )

            try:
                page = browser.new_page(
                    viewport={"width": 1920, "height": 1080}
                )

                query = quote_plus(
                    f"{domain} site:zoominfo.com/c/"
                )

                search_url = (
                    f"https://www.google.com/search?q={query}&num=10"
                )

                print("SEARCHING:", search_url, flush=True)

                response = page.goto(
                    search_url,
                    wait_until="domcontentloaded",
                    timeout=30000
                )

                page.wait_for_timeout(3000)

                title = page.title()
                text = page.locator("body").inner_text()

                print("GOOGLE TITLE:", title, flush=True)
                print("GOOGLE TEXT:", text[:3000], flush=True)

                if any(term in text.lower() for term in [
                    "unusual traffic",
                    "our systems have detected",
                    "captcha",
                    "automated queries"
                ]):
                    return jsonify({
                        "revenue": "",
                        "website": "",
                        "status": "Google restricted automated search"
                    })

                hrefs = page.locator("a").evaluate_all(
                    "(els) => els.map(a => a.getAttribute('href')).filter(Boolean)"
                )

                print("TOTAL LINKS:", len(hrefs), flush=True)

                urls = []

                for href in hrefs:
                    result = normalize_result_url(href)

                    if result and result not in urls:
                        urls.append(result)

                print("ZOOMINFO URLS:", urls, flush=True)

                if not urls:
                    return jsonify({
                        "revenue": "",
                        "website": "",
                        "status": "No publicly accessible ZoomInfo result detected"
                    })

                page.goto(
                    urls[0],
                    wait_until="domcontentloaded",
                    timeout=30000
                )

                profile_text = page.locator("body").inner_text()

                if any(term in profile_text.lower() for term in [
                    "sign up",
                    "create account",
                    "free trial",
                    "login"
                ]):
                    return jsonify({
                        "revenue": "",
                        "website": "",
                        "status": "ZoomInfo profile found but behind paywall"
                    })

                html = page.content()

                revenue = extract_revenue(html)
                website = extract_website(html)

                return jsonify({
                    "revenue": revenue,
                    "website": website or "Not found",
                    "status": "Found" if revenue else "Revenue not found on ZoomInfo"
                })

            finally:
                browser.close()

    except Exception as e:
        app.logger.exception("Scraping error")

        return jsonify({
            "revenue": "",
            "website": "",
            "status": "Error: " + str(e)
        }), 500


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 10000))
    )

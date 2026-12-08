from pathlib import Path
import re
from urllib.parse import urljoin
from urllib.request import Request, urlopen
from bs4 import BeautifulSoup

url = "https://arxiv.org/html/2511.14937"
out = Path(r"D:\research-trajectory-demo\research-trajectory-demo\working files\decks\identity-wiki-group-meeting-ff7b2656\media")
out.mkdir(parents=True, exist_ok=True)
request = Request(url, headers={"User-Agent": "Mozilla/5.0"})
html = urlopen(request, timeout=60).read()
soup = BeautifulSoup(html, "html.parser")
for figure in soup.find_all("figure"):
    caption = figure.find("figcaption")
    caption_text = " ".join(caption.get_text(" ", strip=True).split()) if caption else ""
    images = figure.find_all("img")
    if not images:
        continue
    print("\n" + caption_text[:500])
    for index, image in enumerate(images, 1):
        src = urljoin(url, image.get("src", ""))
        print(f"  {src}")
        match = re.match(r"Figure ([123])\s*:", caption_text)
        if match:
            number = match.group(1)
            suffix = f"-{index}" if len(images) > 1 else ""
            target = out / f"cimemories-fig{number}{suffix}.png"
            data = urlopen(Request(src, headers={"User-Agent": "Mozilla/5.0"}), timeout=60).read()
            target.write_bytes(data)
            print(f"  saved {target.name}: {len(data)} bytes")

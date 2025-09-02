import os, re, json, asyncio, argparse
from dotenv import load_dotenv
from playwright.async_api import async_playwright

load_dotenv()
SESSION_FILE="session.json"
OUTFILE="products.json"
BASE_URL=os.getenv("IDEN_BASE_URL","").strip()
EMAIL=os.getenv("IDEN_EMAIL","")
PASSWORD=os.getenv("IDEN_PASSWORD","")

def norm(s): return re.sub(r"\s+"," ",(s or "").strip())
def fnum(s):
    m=re.search(r"[-+]?\d[\d,]*(?:\.\d+)?",s or "")
    return float(m.group(0).replace(",","")) if m else None
def inum(s):
    m=re.search(r"\d+",s or "")
    return int(m.group(0)) if m else None

async def login_if_needed(page):
    if await page.locator("input[type='email'], input[name='email']").first.count():
        await page.fill("input[type='email'], input[name='email']", EMAIL)
        await page.fill("input[type='password'], input[name='password']", PASSWORD)
        await page.get_by_role("button", name=re.compile(r"(sign|log)\s*in", re.I)).click()
        await page.wait_for_load_state("networkidle")

async def open_products(page):
    await page.get_by_role("button", name=re.compile(r"menu", re.I)).click()
    await page.get_by_text("Data Management", exact=False).click()
    await page.get_by_text("Inventory", exact=False).click()
    await page.get_by_text("View All Products", exact=False).click()
    btn=page.get_by_role("button", name=re.compile(r"load product table", re.I))
    if await btn.count(): await btn.click()
    await page.wait_for_load_state("networkidle")

async def get_cards_locator(page):
    region = page.get_by_role("region").filter(has=page.get_by_role("heading", name=re.compile(r"product inventory|product dashboard|products", re.I))).first
    scope = region if await region.count() else page
    cards = scope.get_by_role("listitem")
    if await cards.count(): return cards
    return scope.locator("article, li, div[class*='card'], div:has(h3), div:has(h2)")

async def read_counter(page):
    loc = page.locator("text=/Showing\\s+\\d+\\s+of\\s+\\d+\\s+products/i").first
    if not await loc.count(): return None, None
    t = await loc.inner_text()
    m = re.search(r"Showing\s+(\d+)\s+of\s+(\d+)\s+products", t, re.I)
    if not m: return None, None
    return int(m.group(1)), int(m.group(2))

async def read_remaining(page):
    loc = page.locator("text=/Scroll for more products \\(\\d+ remaining\\)/i").first
    if not await loc.count(): return None
    t = await loc.inner_text()
    m = re.search(r"\((\d+) remaining\)", t, re.I)
    return int(m.group(1)) if m else None

async def scroll_until_all_loaded(page):
    cards = await get_cards_locator(page)
    loaded = await cards.count()
    cur, total = await read_counter(page)
    rem = await read_remaining(page)
    stable = 0
    while True:
        if total and loaded >= total: break
        if rem is not None and rem <= 0: break
        before = loaded
        await page.mouse.wheel(0, 32000)
        await page.wait_for_timeout(900)
        cards = await get_cards_locator(page)
        loaded = await cards.count()
        cur2, tot2 = await read_counter(page)
        if tot2: total = tot2
        rem = await read_remaining(page)
        if loaded == before: stable += 1
        else: stable = 0
        if stable >= 8: break
    return await get_cards_locator(page)

async def parse_cards(cards):
    n=await cards.count()
    out=[]
    for i in range(n):
        card=cards.nth(i)
        async def tx(sel):
            loc=card.locator(sel).first
            return norm(await loc.inner_text()) if await loc.count() else ""
        name=await tx("h1, h2, h3, [data-testid='product-name'], [role='heading']")
        price=await tx(":scope >> text=/^Price/i")
        pid=await tx(":scope >> text=/^ID\\s*:/i")
        cat=await tx(":scope >> text=/Automotive|Electronics|Grocery|Home|Toys|Fashion|Sports|Health|Office|Garden|Books|Clothing/i")
        rating=await tx(":scope >> text=/Rating/i")
        upd=await tx(":scope >> text=/Updated/i")
        desc=await tx(":scope >> text=/^Description/i >> xpath=..")
        out.append({
            "name": name or None,
            "price": fnum(price),
            "id": inum(pid),
            "category": cat or None,
            "rating": fnum(rating),
            "updated": upd or None,
            "description": desc or None,
        })
    return out

async def main(headless):
    if not BASE_URL: raise SystemExit("Set IDEN_BASE_URL in .env")
    async with async_playwright() as p:
        browser=await p.chromium.launch(headless=headless)
        context=await (browser.new_context(storage_state=SESSION_FILE) if os.path.exists(SESSION_FILE) else browser.new_context())
        page=await context.new_page()
        await page.goto(BASE_URL, wait_until="load")
        await login_if_needed(page)
        await context.storage_state(path=SESSION_FILE)
        try: await page.goto("https://hiring.idenhq.com/challenge", wait_until="load")
        except: pass
        await open_products(page)
        cards = await scroll_until_all_loaded(page)
        items = await parse_cards(cards)
        dedup={}
        for d in items:
            key=d.get("id") or (d.get("name"), d.get("price"))
            dedup[key]=d
        items=list(dedup.values())
        with open(OUTFILE,"w",encoding="utf-8") as f:
            json.dump({"count":len(items),"products":items}, f, indent=2, ensure_ascii=False)
        print(f"✅ Saved {len(items)} products to {OUTFILE}")
        await browser.close()

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--headful",action="store_true")
    args=ap.parse_args()
    asyncio.run(main(headless=not args.headful))

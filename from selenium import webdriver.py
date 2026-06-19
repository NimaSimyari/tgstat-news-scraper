from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.common.exceptions import StaleElementReferenceException
from webdriver_manager.chrome import ChromeDriverManager
import sqlite3
import time
import re

print(" Starting...")

# ─────────────────────────────────────────
#  DB SETUP
# ─────────────────────────────────────────
conn = sqlite3.connect("tgstat_news.db")
cur = conn.cursor()
cur.execute("""
    CREATE TABLE IF NOT EXISTS channels (
        id              TEXT PRIMARY KEY,
        name_of_channel TEXT,
        bio             TEXT,
        subscribers     TEXT,
        last_time       TEXT,
        inner_link      TEXT
    )
""")
conn.commit()
print(" Database ready: tgstat_news.db")

# ─────────────────────────────────────────
#  CHROME SETUP
# ─────────────────────────────────────────
options = Options()
options.add_argument("--start-maximized")
options.add_argument("--disable-blink-features=AutomationControlled")
options.add_experimental_option("excludeSwitches", ["enable-automation"])

print(" Opening Chrome...")
driver = webdriver.Chrome(
    service=Service(ChromeDriverManager().install()),
    options=options
)
print(" Chrome opened!")

driver.get("https://ir.tgstat.com/news")
print("⏳ Waiting for page to load...")
time.sleep(3)

print("\n🔐 Please log in to tgstat in the Chrome window.")
print("   When done, type  'now'  and press Enter to start scraping.")
while True:
    cmd = input(">>> ").strip().lower()
    if cmd == "now":
        break
    print("   Type 'now' to start.")

print("✅ Starting scrape...\n")

# ─────────────────────────────────────────
#  SHOW MORE BUTTON LOCATORS
# ─────────────────────────────────────────
SHOW_MORE_CSS = "button.lm-button"
SHOW_MORE_XPATH = "/html/body/div/div/div[1]/div[2]/div[3]/form/div[3]/div/button"

already_seen = set()


def find_show_more_button():
    """Try the CSS selector first, then fall back to the exact XPath."""
    try:
        btn = driver.find_element(By.CSS_SELECTOR, SHOW_MORE_CSS)
        if btn.is_displayed():
            return btn
    except Exception:
        pass
    try:
        btn = driver.find_element(By.XPATH, SHOW_MORE_XPATH)
        if btn.is_displayed():
            return btn
    except Exception:
        pass
    return None


def click_show_more():
    """
    Scroll ONLY to the button itself (never the whole page) and click it.
    Scrolling the whole page to document.body.scrollHeight can overshoot
    the button, trigger the site's own lazy-load early, or hide the button
    behind other elements -- which is why the old script lost it after
    a couple of batches.
    """
    btn = find_show_more_button()
    if btn is None:
        return False

    try:
        driver.execute_script(
            "arguments[0].scrollIntoView({block: 'center', behavior: 'instant'});",
            btn
        )
        time.sleep(0.4)

        # Re-fetch right before clicking, in case the scroll caused a re-render.
        btn = find_show_more_button()
        if btn is None:
            return False

        WebDriverWait(driver, 6).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, SHOW_MORE_CSS))
        )
        driver.execute_script("arguments[0].click();", btn)
        return True

    except StaleElementReferenceException:
        # DOM re-rendered mid-click; try once more with a fresh lookup.
        btn = find_show_more_button()
        if btn is None:
            return False
        driver.execute_script("arguments[0].click();", btn)
        return True

    except Exception as e:
        print(f"   ⚠️ Show more click error: {e}")
        return False


# ─────────────────────────────────────────
#  SCRAPE FUNCTION
# ─────────────────────────────────────────
def scrape_visible_cards():
    cards = driver.find_elements(By.CSS_SELECTOR, 'a.text-body[href*="/channel/@"]')
    print(f"   🔍 Found {len(cards)} cards on page...")
    new_count = 0

    for card in cards:
        try:
            href = card.get_attribute("href") or ""
            match = re.search(r'/channel/(@[\w]+)', href)
            if not match:
                continue
            channel_id = match.group(1)

            if channel_id in already_seen:
                continue
            already_seen.add(channel_id)

            try:
                name = card.find_element(
                    By.CSS_SELECTOR, "div.font-16.text-dark.text-truncate"
                ).text.strip()
            except:
                name = ""

            try:
                bio = card.find_element(
                    By.CSS_SELECTOR, "div.font-14.text-muted.line-clamp-2"
                ).text.strip()
            except:
                bio = ""

            try:
                raw = card.find_element(
                    By.CSS_SELECTOR, "div.font-12.text-truncate b"
                ).text.strip()
                subscribers = raw.replace("\u00a0", "").replace(" ", "")
            except:
                subscribers = ""

            try:
                last_time = card.find_element(
                    By.CSS_SELECTOR, "div.text-center.text-muted.font-12"
                ).text.strip()
            except:
                last_time = ""

            cur.execute("""
                INSERT OR IGNORE INTO channels
                    (id, name_of_channel, bio, subscribers, last_time, inner_link)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (channel_id, name, bio, subscribers, last_time, href))
            new_count += 1

        except Exception as e:
            print(f"   Card error: {e}")
            continue

    conn.commit()
    return new_count, len(cards)


# ─────────────────────────────────────────
#  MAIN LOOP
# ─────────────────────────────────────────
total = 0
page = 1
no_growth_retries_left = 3  # tolerate a couple of slow-loading batches before giving up

while True:
    print(f"\n Batch {page} — scraping...")
    added, card_count_before = scrape_visible_cards()
    total += added
    print(f"    +{added} new  |  Total in DB: {total}")

    if not click_show_more():
        print("\n🏁 No 'Show more' button found — done!")
        break

    print("   🔄 Clicked 'Show more'...")

    # Wait for the card count to actually grow instead of a blind sleep.
    grew = False
    for _ in range(10):  # up to ~5s total
        time.sleep(0.5)
        current_cards = driver.find_elements(By.CSS_SELECTOR, 'a.text-body[href*="/channel/@"]')
        if len(current_cards) > card_count_before:
            grew = True
            break

    if not grew:
        no_growth_retries_left -= 1
        print(f"   ⏳ No new cards appeared yet ({no_growth_retries_left} retries left)...")
        if no_growth_retries_left <= 0:
            print("\n🏁 No growth after multiple clicks — assuming end of list. Done!")
            break
    else:
        no_growth_retries_left = 3  # reset once we see progress again

    page += 1

print(f"\n Finished! {total} channels saved → tgstat_news.db")
driver.quit()
conn.close()
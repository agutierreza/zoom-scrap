import argparse
import json
import os
import sys
import time
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

def parse_arguments():
    """Parse command line arguments for URL, passcode, output prefixes, and display name."""
    parser = argparse.ArgumentParser(description="Scrape Zoom live meeting chat and transcripts in real-time.")
    parser.add_argument(
        "-u", "--url", 
        required=True,
        help="The live Zoom meeting URL."
    )
    parser.add_argument(
        "-p", "--passcode", 
        default=None,
        help="Passcode to join the meeting."
    )
    parser.add_argument(
        "-n", "--name", 
        default="Guest",
        help="Display name when joining the meeting."
    )
    parser.add_argument(
        "-c", "--chat-output", 
        default="live_chat",
        help="Base name for chat output files (generates prefix.json and prefix.md)."
    )
    parser.add_argument(
        "-t", "--transcript-output", 
        default="live_transcript",
        help="Base name for transcript output files (generates prefix.json and prefix.md)."
    )
    parser.add_argument(
        "-d", "--duration", 
        type=int,
        default=3600,
        help="Scraping duration in seconds (default: 3600)."
    )
    parser.add_argument(
        "--headful", 
        action="store_true",
        help="Run browser in headful mode (visible window)."
    )
    return parser.parse_args()

def save_chat_outputs(chat_messages, base_name):
    """Save structured chat messages to JSON and Markdown files."""
    json_path = f"{base_name}.json"
    md_path = f"{base_name}.md"
    
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(chat_messages, f, indent=2, ensure_ascii=False)
        
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("# Zoom Live Chat Transcript\n\n")
        f.write(f"*Last Updated: {time.strftime('%Y-%m-%d %H:%M:%S')}*\n\n")
        f.write("---\n\n")
        
        last_speaker = None
        for msg in chat_messages:
            if msg["is_system"]:
                f.write(f"*System: {msg['text']}*\n\n")
                last_speaker = None
            else:
                if msg["sender"] != last_speaker:
                    time_str = f" ({msg['time']})" if msg['time'] else ""
                    f.write(f"### {msg['sender']}{time_str}\n")
                    last_speaker = msg["sender"]
                f.write(f"{msg['text']}\n\n")

def save_transcript_outputs(transcript_segments, base_name):
    """Save structured transcript segments to JSON and Markdown files."""
    json_path = f"{base_name}.json"
    md_path = f"{base_name}.md"
    
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(transcript_segments, f, indent=2, ensure_ascii=False)
        
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("# Zoom Live Meeting Transcript\n\n")
        f.write(f"*Last Updated: {time.strftime('%Y-%m-%d %H:%M:%S')}*\n\n")
        f.write("---\n\n")
        
        current_speaker = None
        for seg in transcript_segments:
            speaker = seg["speaker"]
            timestamp = seg["time"]
            text = seg["text"]
            
            if speaker != current_speaker:
                if current_speaker is not None:
                    f.write("\n")
                time_str = f" ({timestamp})" if timestamp else ""
                f.write(f"### {speaker}{time_str}\n")
                current_speaker = speaker
                
            f.write(f"{text}\n\n")

def parse_transcript_element(soup_el):
    """Parse a single transcript item element from BS4 soup."""
    # Attempt to extract speaker name, timestamp, and text contents.
    # We will fall back to text layout parsing if specific class selectors fail.
    speaker = ""
    timestamp = ""
    text_content = ""
    
    # Try class-based selector matches first
    speaker_el = soup_el.find(class_=lambda c: c and any(word in c.lower() for word in ["speaker", "name", "user"]))
    time_el = soup_el.find(class_=lambda c: c and any(word in c.lower() for word in ["time", "timestamp"]))
    text_el = soup_el.find(class_=lambda c: c and any(word in c.lower() for word in ["text", "content", "msg"]))
    
    if speaker_el:
        speaker = speaker_el.get_text(strip=True)
    if time_el:
        timestamp = time_el.get_text(strip=True)
    if text_el:
        text_content = text_el.get_text(strip=True)
        
    # If standard classes didn't match, parse using text line structure
    if not text_content or not speaker:
        lines = [line.strip() for line in soup_el.get_text(separator="\n").split("\n") if line.strip()]
        if len(lines) >= 2:
            # Layout assumption: 
            # Line 0: Speaker name
            # Line 1: Timestamp (e.g. 08:30 PM)
            # Line 2+: Spoken text
            if len(lines) >= 3 and (":" in lines[1] and any(x in lines[1].upper() for x in ["AM", "PM", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9"])):
                speaker = lines[0]
                timestamp = lines[1]
                text_content = " ".join(lines[2:])
            else:
                speaker = lines[0]
                text_content = " ".join(lines[1:])
        elif len(lines) == 1:
            text_content = lines[0]
            
    return {
        "speaker": speaker.strip() if speaker else "Unknown Speaker",
        "time": timestamp.strip() if timestamp else time.strftime('%H:%M:%S'),
        "text": text_content.strip()
    }

def main():
    args = parse_arguments()
    
    chat_messages = []
    processed_chat_ids = set()
    transcript_segments = []
    processed_transcript_keys = set()
    
    # Try loading existing files if we are resuming/appending
    chat_json = f"{args.chat_output}.json"
    if os.path.exists(chat_json):
        try:
            with open(chat_json, "r", encoding="utf-8") as f:
                chat_messages = json.load(f)
                processed_chat_ids = set(m["id"] for m in chat_messages)
            print(f"Loaded {len(chat_messages)} existing chat messages.")
        except Exception:
            pass
            
    transcript_json = f"{args.transcript_output}.json"
    if os.path.exists(transcript_json):
        try:
            with open(transcript_json, "r", encoding="utf-8") as f:
                transcript_segments = json.load(f)
                for seg in transcript_segments:
                    key = (seg.get("speaker"), seg.get("time"), seg.get("text"))
                    processed_transcript_keys.add(key)
            print(f"Loaded {len(transcript_segments)} existing transcript segments.")
        except Exception:
            pass

    print("Initialising Playwright...")
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=not args.headful,
            args=["--disable-web-security", "--no-sandbox"]
        )
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 800}
        )
        page = context.new_page()
        
        print(f"Navigating to Zoom meeting: {args.url}")
        page.goto(args.url, wait_until="networkidle")
        
        # Accept cookies if pop up exists
        try:
            page.locator("#onetrust-accept-btn-handler").click(timeout=5000)
            page.wait_for_timeout(1000)
        except Exception:
            pass
            
        # Click Join from browser
        try:
            page.locator('text="Join from browser"').first.click(timeout=5000)
            page.wait_for_timeout(5000)
        except Exception as e:
            print(f"Join from browser click failed: {e}")
            
        webclient = page.frame(name="webclient")
        if not webclient:
            print("webclient frame not found! Exiting.")
            browser.close()
            sys.exit(1)
            
        # Dismiss micro/camera permission dialogue
        print("Dismissing permission prompts...")
        try:
            webclient.wait_for_selector('text="Continue without microphone and camera"', timeout=15000)
            for _ in range(3):
                try:
                    webclient.click('text="Continue without microphone and camera"', timeout=3000)
                    page.wait_for_timeout(1500)
                except Exception:
                    pass
                if webclient.locator('text="Continue without microphone and camera"').count() == 0:
                    print("Permissions dismissed successfully!")
                    break
        except Exception as e:
            print(f"Permissions dismissal failed/timed out: {e}")
            
        # Enter name and join
        try:
            print(f"Entering display name: {args.name}...")
            name_input = webclient.locator("input#input-for-name")
            name_input.fill(args.name)
            page.wait_for_timeout(1000)
            webclient.locator("button.preview-join-button").click()
            page.wait_for_timeout(5000)
            print("Submitted join name.")
        except Exception as e:
            print(f"Name entry/join failed: {e}")
            
        # Enter passcode if requested
        if args.passcode:
            try:
                pass_input = webclient.locator("input#input-for-passcode")
                if pass_input.count() > 0:
                    print(f"Entering passcode: {args.passcode}...")
                    pass_input.fill(args.passcode)
                    page.wait_for_timeout(1000)
                    webclient.locator("button.preview-join-button").click()
                    page.wait_for_timeout(5000)
            except Exception as e:
                print(f"Passcode submission failed: {e}")
                
        # Dismiss recording consent dialog
        try:
            print("Dismissing recording consent dialogue...")
            for _ in range(3):
                try:
                    webclient.locator('button:has-text("OK")').first.click(timeout=3000)
                    page.wait_for_timeout(1500)
                except Exception:
                    pass
        except Exception as e:
            print(f"Recording consent dismissal failed: {e}")
            
        # Dismiss any Got It warnings
        try:
            got_it_btn = webclient.locator('.zmu-btn--primary:has-text("Got it")').first
            if got_it_btn.count() > 0:
                got_it_btn.click()
                page.wait_for_timeout(1000)
        except Exception:
            pass
            
        print("Joined meeting. Starting dynamic chat & transcript scraper loop...")
        start_time = time.time()
        
        chat_current_sender = "System/Unknown"
        
        while time.time() - start_time < args.duration:
            try:
                # 1. Switch to Chat Panel
                print(f"[{time.strftime('%H:%M:%S')}] Swapping to Chat panel...")
                page.mouse.move(640, 400) # Wake up toolbar
                page.wait_for_timeout(500)
                
                try:
                    chat_btn = webclient.locator('button[aria-label="open the chat panel"], button[aria-label^="Chat"]').first
                    chat_btn.evaluate("el => el.click()")
                    page.wait_for_timeout(3000) # Wait for panel mount
                    
                    # Scrape Chat messages
                    chat_items = webclient.locator(".chat-item-container").all()
                    chat_updated = False
                    for item in chat_items:
                        try:
                            item_id = item.get_attribute("id")
                            if not item_id or item_id in processed_chat_ids:
                                continue
                                
                            text_content = item.inner_text().strip()
                            is_sys = item.locator(".chat-item-container__sys").count() > 0
                            
                            sender = ""
                            msg_text = ""
                            timestamp = ""
                            
                            if is_sys:
                                sender = "SYSTEM"
                                msg_text = text_content
                            else:
                                lines = [line.strip() for line in text_content.split('\n')]
                                non_empty_lines = [l for l in lines if l]
                                
                                if len(non_empty_lines) >= 3 and ":" in non_empty_lines[1] and (non_empty_lines[1].endswith("AM") or non_empty_lines[1].endswith("PM")):
                                    sender = non_empty_lines[0]
                                    timestamp = non_empty_lines[1]
                                    
                                    found_count = 0
                                    body_start_idx = 0
                                    for idx, line in enumerate(lines):
                                        if line:
                                            found_count += 1
                                            if found_count == 3:
                                                body_start_idx = idx + 1
                                                break
                                    msg_text = "\n".join(lines[body_start_idx:]).strip()
                                    chat_current_sender = sender
                                else:
                                    sender = chat_current_sender
                                    msg_text = text_content
                                    
                            msg_data = {
                                "id": item_id,
                                "sender": sender,
                                "time": timestamp or time.strftime('%H:%M:%S'),
                                "text": msg_text,
                                "is_system": is_sys,
                                "raw_text": text_content
                            }
                            
                            chat_messages.append(msg_data)
                            processed_chat_ids.add(item_id)
                            chat_updated = True
                            print(f"  [CHAT] {sender}: {msg_text[:60]}")
                        except Exception:
                            continue
                            
                    if chat_updated:
                        save_chat_outputs(chat_messages, args.chat_output)
                        
                except Exception as e:
                    print(f"  Error scraping chat panel: {e}")
                    
                # 2. Switch to Transcript Panel
                print(f"[{time.strftime('%H:%M:%S')}] Swapping to Transcript panel...")
                page.mouse.move(640, 400) # Wake up toolbar
                page.wait_for_timeout(500)
                
                try:
                    # Click More
                    more_btn = webclient.locator('button.footer-button-base__button:has-text("More"), button:has-text("More")').first
                    more_btn.evaluate("el => el.click()")
                    page.wait_for_timeout(1500)
                    
                    # Click Captions
                    captions_item = webclient.locator('.dropdown-item:has-text("Captions"), a:has-text("Captions")').first
                    captions_item.evaluate("el => el.click()")
                    page.wait_for_timeout(1500)
                    
                    # Click View full transcript
                    transcript_item = webclient.locator('.dropdown-item:has-text("View full transcript"), a:has-text("View full transcript")').first
                    transcript_item.evaluate("el => el.click()")
                    page.wait_for_timeout(3000) # Wait for panel mount
                    
                    # Scrape transcript elements inside virtualized list
                    transcription_box = webclient.locator("#full-transcription")
                    if transcription_box.count() > 0:
                        html_content = transcription_box.inner_html()
                        soup = BeautifulSoup(html_content, "html.parser")
                        vlist = soup.find(class_="ReactVirtualized__List")
                        
                        if vlist:
                            children = vlist.find_all(recursive=False)
                            transcript_updated = False
                            
                            for child in children:
                                parsed = parse_transcript_element(child)
                                if parsed["text"]:
                                    key = (parsed["speaker"], parsed["time"], parsed["text"])
                                    if key not in processed_transcript_keys:
                                        transcript_segments.append(parsed)
                                        processed_transcript_keys.add(key)
                                        transcript_updated = True
                                        print(f"  [TRANSCRIPT] {parsed['speaker']}: {parsed['text'][:60]}")
                                        
                            if transcript_updated:
                                save_transcript_outputs(transcript_segments, args.transcript_output)
                                
                except Exception as e:
                    print(f"  Error scraping transcript panel: {e}")
                    
            except Exception as e:
                print(f"Error in main scraping loop: {e}")
                
            # Wait before starting the next swap cycle
            time.sleep(10)
            
        browser.close()
        print("Live scraping session completed.")

if __name__ == "__main__":
    main()

import argparse
import json
import os
import sys
import time
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

def parse_arguments():
    """Parse command line arguments for URL, passcode, and output file."""
    parser = argparse.ArgumentParser(description="Scrape Zoom recording comments and nested replies.")
    parser.add_argument(
        "-u", "--url", 
        required=True,
        help="The Zoom recording share link/URL."
    )
    parser.add_argument(
        "-p", "--passcode", 
        default=None,
        help="Passcode to access the Zoom recording."
    )
    parser.add_argument(
        "-o", "--output", 
        default="comments",
        help="Base name for the output files (will generate output.json and output.md)."
    )
    return parser.parse_args()

def clean_text(element):
    """Clean and strip text from a BeautifulSoup element."""
    if not element:
        return ""
    return element.get_text(strip=True)

def extract_reactions(container):
    """Extract emoji reactions and counts from a container."""
    if not container:
        return []
    reactions = []
    vote_items = container.find_all("span", class_="vote-item")
    for item in vote_items:
        emoji_el = item.find("span", class_="vote-emoji")
        count_el = item.find("span", class_="vote-count")
        if emoji_el:
            emoji = emoji_el.get_text(strip=True)
            count = int(count_el.get_text(strip=True)) if count_el else 1
            reactions.append({"emoji": emoji, "count": count})
    return reactions

def parse_message_element(msg_soup):
    """Parse a single comment or reply element into a dictionary."""
    name_el = msg_soup.find("div", class_="name")
    name = name_el.get("title", name_el.get_text(strip=True)) if name_el else "Unknown"
    
    time_el = msg_soup.find("div", class_="time")
    time_str = clean_text(time_el) if time_el else ""
    
    content_el = msg_soup.find("div", class_="html-content")
    content = clean_text(content_el) if content_el else ""
    
    return {
        "id": msg_soup.get("id", ""),
        "name": name,
        "time": time_str,
        "content": content,
        "reactions": [],
        "replies": []
    }

def extract_comments_from_html(html_content):
    """Parse the page HTML and extract structured comments and replies, resolving consecutive messages."""
    soup = BeautifulSoup(html_content, "html.parser")
    all_messages = soup.find_all("div", class_="im-message")
    
    top_level_comments = []
    
    # State tracking to resolve grouped consecutive messages from the same sender
    last_comment_name = "Unknown"
    last_comment_time = ""
    
    for msg in all_messages:
        # Verify if this message is inside a reply list (and is therefore a reply)
        is_reply = False
        parent = msg.parent
        while parent:
            if parent.name == "div" and "replay-list" in parent.get("class", []):
                is_reply = True
                break
            parent = parent.parent
            
        if not is_reply:
            comment_data = parse_message_element(msg)
            
            # Resolve blank consecutive comments from same sender
            if comment_data["name"] in ("Unknown", ""):
                comment_data["name"] = last_comment_name
                if not comment_data["time"]:
                    comment_data["time"] = last_comment_time
            else:
                last_comment_name = comment_data["name"]
                last_comment_time = comment_data["time"]
            
            # Extract reactions: 
            # 1. From message body
            body_reactions = extract_reactions(msg.find("div", class_="message-content"))
            # 2. From reply header (if replies exist)
            reply_list_container = msg.find("div", class_="im-reply-list")
            header_reactions = []
            if reply_list_container:
                reply_header = reply_list_container.find("div", class_="im-reply-header")
                header_reactions = extract_reactions(reply_header)
            
            # Combine duplicate reactions across both containers
            combined_reactions = {}
            for r in body_reactions + header_reactions:
                emoji = r["emoji"]
                combined_reactions[emoji] = combined_reactions.get(emoji, 0) + r["count"]
            comment_data["reactions"] = [{"emoji": k, "count": v} for k, v in combined_reactions.items()]
            
            # Find and associate replies
            if reply_list_container:
                reply_messages = reply_list_container.find_all("div", class_="im-message")
                last_reply_name = "Unknown"
                last_reply_time = ""
                
                for rm in reply_messages:
                    reply_data = parse_message_element(rm)
                    
                    # Resolve blank consecutive replies
                    if reply_data["name"] in ("Unknown", ""):
                        reply_data["name"] = last_reply_name
                        if not reply_data["time"]:
                            reply_data["time"] = last_reply_time
                    else:
                        last_reply_name = reply_data["name"]
                        last_reply_time = reply_data["time"]
                    
                    # Extract reply reactions
                    reply_data["reactions"] = extract_reactions(rm.find("div", class_="message-content"))
                    comment_data["replies"].append(reply_data)
            
            top_level_comments.append(comment_data)
            
    return top_level_comments

def format_reactions_markdown(reactions):
    """Format list of reactions as a pretty markdown string."""
    if not reactions:
        return ""
    items = [f"{r['emoji']} ({r['count']})" for r in reactions]
    return f"*Reactions: {', '.join(items)}*"

def save_outputs(comments, base_name):
    """Save structured comments to JSON and Markdown files."""
    json_path = f"{base_name}.json"
    md_path = f"{base_name}.md"
    
    # Save JSON file
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(comments, f, indent=2, ensure_ascii=False)
    print(f"Saved structured JSON to: {json_path}")
    
    # Save Markdown file
    total_replies = sum(len(c["replies"]) for c in comments)
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("# Zoom Recording Comments & Replies\n\n")
        f.write(f"**Total Top-Level Comments:** {len(comments)}  \n")
        f.write(f"**Total Replies:** {total_replies}\n\n")
        f.write("---\n\n")
        
        for idx, comment in enumerate(comments, 1):
            f.write(f"### {idx}. {comment['name']} ({comment['time']})\n")
            reactions_md = format_reactions_markdown(comment["reactions"])
            if reactions_md:
                f.write(f"{reactions_md}  \n")
            f.write(f"{comment['content']}\n\n")
            
            if comment["replies"]:
                f.write("**Replies:**\n")
                for reply in comment["replies"]:
                    reactions_md = format_reactions_markdown(reply["reactions"])
                    reactions_suffix = f" {reactions_md}" if reactions_md else ""
                    f.write(f"> **{reply['name']}** ({reply['time']}){reactions_suffix}:  \n")
                    f.write(f"> {reply['content']}\n>\n")
                f.write("\n")
            f.write("---\n\n")
            
    print(f"Saved formatted markdown to: {md_path}")

def main():
    args = parse_arguments()
    
    os.makedirs("screenshots", exist_ok=True)
    
    print("Initialising Playwright...")
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--disable-web-security", "--no-sandbox"]
        )
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 800}
        )
        page = context.new_page()
        
        print(f"Navigating to: {args.url}")
        page.goto(args.url, wait_until="networkidle")
        page.screenshot(path="screenshots/01_initial_page.png")
        
        # Determine if passcode is required
        passcode_selector = 'input[type="password"], input#passcode, input[name="password"]'
        if page.locator(passcode_selector).count() > 0:
            if not args.passcode:
                print("Error: Passcode field detected, but no passcode was provided via --passcode.")
                sys.exit(1)
            print("Passcode field detected. Submitting credentials...")
            page.locator(passcode_selector).first.fill(args.passcode)
            page.screenshot(path="screenshots/02_passcode_filled.png")
            
            # Click submit button
            submit_btn_selector = '#passcode_btn'
            page.locator(submit_btn_selector).first.click()
            
            # Wait for transition/navigation
            page.wait_for_timeout(5000)
            page.screenshot(path="screenshots/03_after_submit.png")
        
        # Verify page loaded
        print(f"Current URL: {page.url}")
        print(f"Page Title: {page.title()}")
        
        # Wait for chat/comments panel to render in the DOM
        print("Waiting for chat/comments panel to populate...")
        # Locate the list of messages by class name (allow hidden elements)
        try:
            page.wait_for_selector(".im-message", state="attached", timeout=15000)
            print("Chat panel messages detected in DOM.")
        except Exception:
            print("Warning: Timed out waiting for '.im-message' selector to attach. The recording may have no comments, or they are slow to load.")
            
        # Give an extra buffer for all components to complete rendering
        page.wait_for_timeout(5000)
        page.screenshot(path="screenshots/04_final_loaded.png")
        
        # Retrieve the page HTML and extract comments
        print("Extracting comments...")
        html_content = page.content()
        comments = extract_comments_from_html(html_content)
        
        # Save output files
        if comments:
            save_outputs(comments, args.output)
            print(f"Successfully scraped {len(comments)} top-level comments.")
        else:
            print("No comments found on the page.")
            
        browser.close()
        print("Scrape process completed.")

if __name__ == "__main__":
    main()

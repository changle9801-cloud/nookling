# Platform tools and browsing

English · [中文](platform-browsing.zh-CN.md)

Xiaoheihe (小黑盒), Bilibili and YouTube can be given to members as tools: in their own time they scroll, search, read posts and comments, and listen to videos. Everything is read-only; members cannot post, comment or like.

## How to use it

1. Add Xiaoheihe, Bilibili or YouTube under **扩展 / Extensions → 对外 / Outside → Add a tool**. Each card has its own settings, and one platform can be added more than once (different accounts, say). Open a card to switch its features on and off one by one, sign in, and see which tools it really has.
2. In **模型管理 / Models**, tick the platform under **Tools it can take** for a kind of furniture.
3. In **布置 / Arrange**, click one piece of that furniture, turn the tool on, and choose who may use it.

Members can then go to that piece in their own time and look around.

| Platform | Supported | Not yet |
| --- | --- | --- |
| Xiaoheihe | Home feed with paging, searching posts, reading a post, reading comments with paging, viewing a post's images | Posting, commenting, replying, liking |
| Bilibili | QR sign-in, home recommendations with "another batch", searching videos, speech-to-text of a video, frames from a video, hot and newest comments (with a few replies) | Commenting |
| YouTube | Searching videos, speech-to-text of a video, frames from a video | Home recommendations, reading comments, commenting |

Features not supported yet show **Not supported yet** on the card. A Xiaoheihe post's text comes without its comments or images; speech-to-text comes without frames. With search off, the home feed still works.

Speech-to-text needs ffmpeg and a speech model, and frames need ffmpeg: see **设置 / Settings → Environment**.

## Accounts

- **Xiaoheihe:** click **Sign in / sign in again** on the card, scan the QR code with the Xiaoheihe app on your phone and confirm; **Check account** tells you whether the sign-in still holds. A connection that is not signed in is not offered to members.
  - Scanning opens a browser in the background (Edge, Chrome, or Playwright's own Chromium); the first time, Playwright is installed with uv. On a machine without a desktop, run `uv run --with 'playwright>=1.58,<2' playwright install --with-deps chromium` as the same user that runs Nookling. The Docker image does not include Playwright's Chromium, so run that inside the container before signing in there. Reading with an account already signed in needs no browser.
- **Bilibili:** click **Sign in / sign in again** on the card, scan with the Bilibili app and confirm on the phone. The QR code comes from the web sign-in API, no browser needed. The account is checked before it is saved; an expired or cancelled QR code leaves the earlier sign-in alone. Importing a `cookies.txt` by hand also works.
- **YouTube:** anonymous by default; for content that needs an account, import a Netscape-format `cookies.txt` on the card. Each connection keeps its own; import again when the cookies expire. A saved file does not mean the platform has accepted it.

Sign-in files are kept in the data directory under `accounts/<connection id>/`. They are never sent to a model or shown on the page. They are credentials: protect them like the database when you back up the data directory.

**Captchas:** if Xiaoheihe asks for a captcha on the home feed or search, requests stop and cool down for five minutes. If it asks when reading a post, only posts, comments and images stop; the feed and search go on, and a repair is filed. It is tried again after **Fixed** on the **报修 / Repairs** page or a fresh sign-in. Nookling never solves captchas automatically and does not disguise itself as a browser to avoid them.

## Browsing

A browse may have no topic. On a platform with a feed she may scroll a page first, then read a post, its comments or images if something interests her, page on, or leave. Thoughts, notes, memories and sharing in the chat are all optional; a browse with nothing to say still counts as done, and still counts towards limits and costs. A tool that failed is never told as something she saw.

The daily count limits and the per-turn call budget still apply.

Bilibili recommendations need no keywords and return the title, uploader, length and link; `next_page` brings another batch. A list of recommendations does not mean she watched them; she may then choose speech-to-text, frames or comments. The platform decides what it recommends, and batches can repeat. Comments come as `hot` or `new`, a part of the top-level comments and a few replies per batch; `next_cursor` is passed back as is for the next batch. When the platform asks for verification, the sign-in has expired or comments are closed, it fails plainly and is not worked around.

## Images from tools

A feature switched off is removed both from the model's tool list and from the actual tool server, for API and command-line members alike. Images a tool returns go to the model as images: for Anthropic inside the matching `tool_result`; for OpenAI-compatible APIs as one image message, with where each came from, after all the text tool replies. The chosen model must accept images. Images too large or too many are said so, never passed off as seen.

## Where the APIs come from

- **Bilibili:** the web QR sign-in, home recommendation and comment APIs, implemented from the community-kept [API notes](https://github.com/bilibili-plugins/bilibili-api-collect), including WBI signing. This adapts the website's APIs; it is not Bilibili's official MCP. Read-only; the owner handles scanning, confirming and the account files, and members' tools have no way to sign in or post.
- **Xiaoheihe:** the read-only APIs and signing come from [Insect-rippler/XIAOHEIHE_MCP](https://github.com/Insect-rippler/XIAOHEIHE_MCP) (reference commit `d8935f9e8640c78bc3154fa9d6f277cb245a06c1`), rewritten in Python here under its MIT licence (`src/nookling/mcp_servers/XIAOHEIHE-LICENSE.txt`). None of its posting features were brought over. The site's APIs may change; the automated tests use fixed signing samples and mocked replies, and real content can only be checked once signed in. Some images are refused by the site's CDN (403); that image is then reported as not seen.

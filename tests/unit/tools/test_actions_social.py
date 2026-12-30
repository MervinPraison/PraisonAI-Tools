"""Social network tools: the model sees each action and argument, and each argument arrives."""

import pytest
from action_cases import check_tool

CASES = {
    "XTool": [
        "post -> post(text)",
        "search -> search(query, max_results)",
        "get_user -> get_user(username)",
    ],
    "RedditTool": [
        "search -> search(query, subreddit, sort, time_filter, limit)",
        "hot -> get_hot(subreddit, limit)",
        "top -> get_top(subreddit, time_filter, limit)",
        "new -> get_new(subreddit, limit)",
        "get_post -> get_post(post_id)",
        "get_comments -> get_comments(post_id, limit)",
        "subreddit_info -> get_subreddit_info(subreddit)",
        "post_comment -> post_comment(post_id, body)",
        "submit_post -> submit_post(subreddit, title, body, url)",
    ],
    "YouTubeTool": [
        "search -> search(query, limit, video_type, order)",
        "video -> get_video(video_id)",
        "channel -> get_channel(channel_id)",
        "transcript -> get_transcript(video_id, language)",
        "comments -> get_comments(video_id, limit)",
    ],
    "LinkedInTool": [
        "post_text -> post_text(text, visibility, as_org)",
        "post_image -> post_image(text, image_url, image_path, title, as_org)",
        "post_article -> post_article(text, article_url, title, description, as_org)",
        "get_profile -> get_profile()",
        "delete_post -> delete_post(post_urn)",
    ],
    "FacebookTool": [
        "post_text -> post_text(text, page_id)",
        "post_image -> post_image(text, image_url, image_path, page_id)",
        "post_link -> post_link(text, link, page_id)",
        "post_video -> post_video(text, video_url, video_path, title, page_id)",
        "get_page_info -> get_page_info(page_id)",
        "get_posts -> get_posts(page_id, limit)",
        "delete_post -> delete_post(post_id)",
    ],
    "InstagramTool": [
        "post_image -> post_image(image_url, caption, location_id, user_tags)",
        "post_carousel -> post_carousel(image_urls, caption)",
        "post_reel -> post_reel(video_url, caption, share_to_feed)",
        "get_media -> get_media(limit)",
        "get_account_info -> get_account_info()",
    ],
    "ThreadsTool": [
        "post_text -> post_text(text)",
        "post_image -> post_image(image_url, text)",
        "post_video -> post_video(video_url, text)",
        "post_carousel -> post_carousel(items, text)",
        "get_threads -> get_threads(limit)",
        "get_profile -> get_profile()",
    ],
    "TikTokTool": [
        "get_creator_info -> get_creator_info()",
        "post_video -> post_video(video_url, video_path, title, privacy_level, disable_duet, disable_comment, disable_stitch, brand_content_toggle, brand_organic_toggle)",
        "get_post_status -> get_post_status(publish_id)",
        "post_photo -> post_photo(photo_urls, title, privacy_level, disable_comment)",
    ],
}


@pytest.mark.parametrize("class_name", CASES)
def test_run(monkeypatch, class_name):
    check_tool(monkeypatch, class_name, CASES[class_name])

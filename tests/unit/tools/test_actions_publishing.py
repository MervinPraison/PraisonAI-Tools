"""Publishing tools: the model sees each action and argument, and each argument arrives."""

import pytest
from action_cases import check_tool

CASES = {
    "PinterestTool": [
        "create_pin -> create_pin(board_id, title, description, image_url, image_base64, link, alt_text, note)",
        "create_video_pin -> create_video_pin(board_id, video_url, cover_image_url, title, description, link)",
        "list_boards -> list_boards(page_size)",
        "get_pin -> get_pin(pin_id)",
        "delete_pin -> delete_pin(pin_id)",
        "get_account_info -> get_account_info()",
    ],
    "MediumTool": [
        "get_user -> get_user()",
        "publish_post -> publish_post(title, content, content_format, tags, publish_status, canonical_url, notify_followers)",
        "publish_to_publication -> publish_to_publication(publication_id, title, content, content_format, tags, publish_status, canonical_url, notify_followers)",
        "list_publications -> list_publications()",
    ],
    "HeyGenTool": [
        "list_avatars -> list_avatars()",
        "list_avatar_groups -> list_avatar_groups()",
        "list_group_avatars -> list_group_avatars(group_id)",
        "get_avatar_details -> get_avatar_details(avatar_id)",
        "list_voices -> list_voices()",
        "list_voice_locales -> list_voice_locales()",
        "generate_video -> generate_video(script, avatar_id, voice_id, title, width, height, avatar_style, speed, pitch, background_type, background_value, background_url, callback_url, caption)",
        "generate_video_with_audio -> generate_video_with_audio(avatar_id, audio_asset_id, audio_url, title, width, height, avatar_style, background_type, background_value, background_url, callback_url, caption)",
        "generate_video_multi_scene -> generate_video_multi_scene(scenes, title, width, height, callback_url, caption)",
        "video_status -> video_status(video_id)",
        "wait_for_video -> wait_for_video(video_id, poll_interval, max_wait)",
        "list_videos -> list_videos()",
        "delete_video -> delete_video(video_id)",
        "upload_asset -> upload_asset(file_path, content_type)",
        "list_assets -> list_assets()",
        "delete_asset -> delete_asset(asset_id)",
        "get_remaining_quota -> get_remaining_quota()",
        "get_user_info -> get_user_info()",
        "list_templates -> list_templates()",
        "get_template -> get_template(template_id)",
        "generate_from_template -> generate_from_template(template_id, variables, title, callback_url)",
        "translate_video -> translate_video(video_url, target_language, title, callback_url)",
        "list_supported_languages -> list_supported_languages()",
    ],
    "SpotifyTool": [
        "search -> search(query, limit)",
        "search_artists -> search_artists(query, limit)",
        "get_track -> get_track(track_id)",
        "get_artist -> get_artist(artist_id)",
        "get_artist_top_tracks -> get_artist_top_tracks(artist_id, country)",
    ],
    "WordPressTool": [
        "check_duplicate -> check_duplicate(title, content)",
        "check_duplicates_batch -> check_duplicates_batch(items)",
        "create_post -> create_post(title, content, status, category, author)",
    ],
    "CapsuleTool": [
        "run_code -> run_code(code)",
        "preload -> preload()",
    ],
}


@pytest.mark.parametrize("class_name", CASES)
def test_run(monkeypatch, class_name):
    check_tool(monkeypatch, class_name, CASES[class_name])

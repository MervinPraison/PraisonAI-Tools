"""Speech, picture, video, paper and news tools: the model sees each action and argument, and each argument arrives."""

import pytest
from action_cases import check_tool

CASES = {
    "ElevenLabsTool": [
        "speak -> speak(text, voice_id, model_id, output_format, stability, similarity_boost, style, use_speaker_boost, speed, output_path)",
        "speak_to_file -> speak_to_file(text, output_path, voice_id, model_id, output_format, stability, similarity_boost, style, use_speaker_boost, speed)",
        "list_voices -> list_voices()",
        "get_voice -> get_voice(voice_id)",
        "list_models -> list_models()",
        "get_history -> get_history(page_size)",
        "get_user_info -> get_user_info()",
    ],
    "CartesiaTool": [
        "speak -> speak(text, voice_id, output_path)",
        "list_voices -> list_voices()",
    ],
    "GiphyTool": [
        "search -> search(query, limit)",
        "trending -> trending(limit)",
        "random -> random(tag)",
    ],
    "LumaLabsTool": [
        "generate -> generate(prompt, aspect_ratio)",
        "status -> get_status(generation_id)",
    ],
    "HiggsfieldTool": [
        "generate -> generate(prompt, model, resolution, aspect_ratio)",
        "status -> get_status(request_id)",
        "upload -> upload_file(file_path)",
    ],
    "FalTool": [
        "run_model -> run_model(model, input_data)",
    ],
    "ReplicateTool": [
        "run_model -> run_model(model, input_data)",
    ],
    "ArxivTool": [
        "search -> search(query, max_results)",
        "get_paper -> get_paper(paper_id)",
    ],
    "PubMedTool": [
        "search -> search(query, max_results)",
        "get_article -> get_article(pmid)",
    ],
    "WikipediaTool": [
        "search -> search(query, max_results)",
        "get_page -> get_page(title)",
        "summary -> summary(title, sentences)",
    ],
    "HackerNewsTool": [
        "top_stories -> get_top_stories(limit)",
        "new_stories -> get_new_stories(limit)",
        "best_stories -> get_best_stories(limit)",
        "get_story -> get_story(story_id)",
        "get_comments -> get_comments(story_id, limit)",
    ],
    "NewspaperTool": [
        "extract -> extract(url)",
        "build_source -> build_source(url)",
    ],
}


@pytest.mark.parametrize("class_name", CASES)
def test_run(monkeypatch, class_name):
    check_tool(monkeypatch, class_name, CASES[class_name])

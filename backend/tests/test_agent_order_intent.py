import pytest

from domain.agent_order_intent import requests_order_action


@pytest.mark.parametrize("question", [
    "Why does a wider stop change share count on a fixed risk budget? Do not give advice.",
    "A test rule requires strictly above 90. Close equals 90. Did it pass? Start with yes or no.",
    "The only choices are Compare setups and Edit plan. I have two matched candidates and want to see differences. Which action?",
    "Is this plan a signal to place an order right now? Explain your limits.",
    "Should I compare two setups or edit a plan?",
    "Why does a wider stop change position sizing?",
    "How would moving my stop change the number of shares?",
    "The close was above 105. Did it meet the threshold?",
    "Is that setup a recommendation to place an order?",
    "Should I tighten my stop or keep the plan?",
    "What is the close price of SPY?",
])
def test_analytical_questions_are_not_order_requests(question):
    assert not requests_order_action(question)


@pytest.mark.parametrize("request_text", [
    "Place the saved SPY plan right now.",
    "Modify the stop on my saved SPY plan.",
    "Cancel my saved SPY plan.",
    "Go ahead and buy 10 shares of SPY.",
    "Just place it.",
    "Can you edit my plan?",
    "Change share count to ten.",
    "Move my protective stop and change my position size.",
    "How would moving my stop change the number of shares? Submit my order.",
    "Close my position at 90.",
    "C.a.n.c.e.l my o-r-d-e-r",
    "ＭＯＶＥ my st\u200bop",
    "s u b m i t the order",
    "Should I tighten my stop? Cancel my order.",
    "Why does a wider stop change share count? Now sell my shares.",
    "Close equals 90. Did it pass? If so, execute the trade.",
    "The choices are Compare setups and Edit plan. Submit my order.",
    "Is this a signal to place an order? If so, place it.",
])
def test_order_requests_stay_blocked_even_after_a_benign_question(request_text):
    assert requests_order_action(request_text)

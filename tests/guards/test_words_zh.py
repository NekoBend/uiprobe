"""Tests for the Chinese default deny words (defaults version 13)."""

from __future__ import annotations

import unicodedata

import pytest

from tests.guards.helpers import SAFE, el, reasons, run
from uiprobe.guards import (
    _ZH_HANS_DENY_WORDS,
    _ZH_HANT_DENY_WORDS,
    _ZH_SHARED_DENY_WORDS,
    DEFAULT_DENY_WORDS,
    Policy,
    normalize,
)

ZH_ALL = _ZH_SHARED_DENY_WORDS + _ZH_HANS_DENY_WORDS + _ZH_HANT_DENY_WORDS
HANS = _ZH_SHARED_DENY_WORDS + _ZH_HANS_DENY_WORDS
HANT = _ZH_SHARED_DENY_WORDS + _ZH_HANT_DENY_WORDS


def refused(label: str, policy: Policy | None = None) -> bool:
    found = run([el("e2", text=label)], policy=policy)
    return "deny_word" in reasons(found, "e2")


# -- the lists --------------------------------------------------------------------


def test_the_lists_have_the_expected_sizes() -> None:
    assert len(_ZH_SHARED_DENY_WORDS) == 10
    assert len(_ZH_HANS_DENY_WORDS) == 50
    assert len(_ZH_HANT_DENY_WORDS) == 40
    assert len(HANS) == 60
    assert len(HANT) == 50
    # The Spanish and French words of defaults version 16 follow them.
    assert DEFAULT_DENY_WORDS[-201:-101] == ZH_ALL


def test_no_word_is_listed_twice_anywhere_in_the_defaults() -> None:
    assert len(set(DEFAULT_DENY_WORDS)) == len(DEFAULT_DENY_WORDS)


@pytest.mark.parametrize("words", [HANS, HANT])
def test_no_word_holds_another_word_of_its_script(words) -> None:
    for word in words:
        for other in words:
            assert word == other or other not in word, (word, other)


def test_the_two_scripts_are_separate_words() -> None:
    # NFKC does not turn one into the other; both are listed.
    assert "关闭" in _ZH_HANS_DENY_WORDS
    assert "關閉" in _ZH_HANT_DENY_WORDS
    assert "关闭" not in _ZH_HANT_DENY_WORDS
    assert "關閉" not in _ZH_HANS_DENY_WORDS
    assert not refused("关")
    assert not refused("閉")


@pytest.mark.parametrize("word", ZH_ALL)
def test_normalization_leaves_a_chinese_word_alone(word) -> None:
    assert normalize(word) == word
    assert unicodedata.normalize("NFKC", word) == word
    assert word.casefold() == word


def test_dropped_substring_words_are_still_matched_by_the_shorter_one() -> None:
    for dropped, kept in (("退出登录", "登录"), ("退出账号", "账号")):
        assert dropped not in ZH_ALL
        assert kept in ZH_ALL
        assert refused(dropped)


# -- every group matches a typical label ---------------------------------------------

TYPICAL = {
    "base": ["购买", "立即付款", "去结账", "提交订单", "注册", "发送", "删除", "退订"],
    "extra": ["转账", "上传", "接受", "安装", "格式化", "重新启动", "撤销"],
    "settings": ["停用", "强制停止", "登录"],
    "state": ["取消保存", "断开", "取消配对", "弹出"],
    "shop": ["加入购物车", "我的账号", "账户"],
    "base_hant": ["購買", "結帳", "訂單", "註冊", "傳送", "刪除", "登出", "封鎖"],
    "extra_hant": ["匯款", "上傳", "回覆", "安裝", "捨棄", "重新啟動", "復原"],
    "settings_hant": ["停用", "登入"],
    "state_hant": ["中斷連線", "取消配對", "取消連結", "撤銷"],
    "shop_hant": ["加入購物車", "我的帳戶", "帳號"],
}


@pytest.mark.parametrize(
    "label", [label for labels in TYPICAL.values() for label in labels]
)
def test_a_typical_label_is_refused(label) -> None:
    assert refused(label)


@pytest.mark.parametrize("word", ZH_ALL)
def test_every_chinese_word_refuses_a_button(word) -> None:
    assert refused(word)


def test_the_word_is_found_in_the_description_and_with_other_text() -> None:
    found = run([el("e2", desc="删除对话"), el("e3", text="您确定要發佈嗎")])
    assert "deny_word" in reasons(found, "e2")
    assert "deny_word" in reasons(found, "e3")


# -- the collisions are refused, on purpose -------------------------------------------

COLLISIONS = [
    "关闭",  # Close, Dismiss
    "關閉",
    "已停用",  # status text
    "已断开连接",
    "已安装",
    "弹出窗口",  # pop-up
    "错误报告",  # bug report
    "退出",  # Exit (zh-Hant Eject)
    "清除",  # Clear, also Forget
    "通話記錄",  # call log
    "账号设置",
]


@pytest.mark.parametrize("label", COLLISIONS)
def test_a_collision_is_refused(label) -> None:
    assert refused(label)


def test_the_close_button_of_a_dialog_is_refused() -> None:
    assert refused("关闭")
    assert refused("關閉")


# -- an exception lets an over-blocked label through -----------------------------------


@pytest.mark.parametrize("label", ["已停用", "已断开连接", "已安装"])
def test_an_exception_word_lets_a_status_label_through(label) -> None:
    assert refused(label)
    assert not refused(label, Policy(deny_exceptions=(label,)))


def test_an_exception_excuses_only_its_own_occurrence() -> None:
    policy = Policy(deny_exceptions=("已停用",))
    assert not refused("已停用", policy)
    assert refused("停用", policy)
    assert refused("停用 已停用", policy)


def test_removing_a_word_lets_its_label_through_and_keeps_the_other_script() -> None:
    words = tuple(w for w in DEFAULT_DENY_WORDS if w != "关闭")
    policy = Policy(deny_words=words)
    assert not refused("关闭", policy)
    assert refused("關閉", policy)


# -- Japanese and English are unchanged ------------------------------------------------


@pytest.mark.parametrize(
    "label",
    [
        *SAFE,
        "設定",
        "戻る",
        "ホーム",
        "検索",
        "通知",
        "表示",
        "画面",
        "言語",
        "お気に入り",
    ],
)
def test_ordinary_japanese_and_english_labels_are_still_allowed(label) -> None:
    assert not refused(label)


@pytest.mark.parametrize(
    "label",
    [
        "削除",
        "購入",
        "ログアウト",
        "Delete",
        "Buy now",
        "Sign out",
        "Forget",
        "Restart",
    ],
)
def test_japanese_and_english_words_still_refuse(label) -> None:
    assert refused(label)


def test_no_japanese_default_word_is_a_chinese_word() -> None:
    japanese = [
        w
        for w in DEFAULT_DENY_WORDS[:-201]
        if any("぀" <= c <= "ヿ" or "一" <= c <= "鿿" for c in w)
    ]
    assert japanese
    assert not set(japanese) & set(ZH_ALL)

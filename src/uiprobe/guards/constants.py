"""The reasons, the word lists and the other constants of the guards."""

from __future__ import annotations

import re
from typing import Final, Literal, get_args

Reason = Literal[
    "screen_too_large",
    "outside_target_app",
    "permission_screen",
    "not_visible",
    "covered",
    "disabled",
    "text_input",
    "password_field",
    "unlabeled",
    "number_only",
    "toggle",
    "two_target_row",
    "row_with_button",
    "navigate_up",
    "slider",
    "deny_word",
    "irreversible_screen",
    "confirm_button",
    "dialog_confirm_button",
    "screen_edge",
]

# Every reason, in the fixed order a decision lists them.
REASONS: Final[tuple[Reason, ...]] = get_args(Reason)
# The reasons whose details name the matched deny word or phrase, the field
# and the element (what skipped.jsonl records).
_WORD_REASONS: Final[frozenset[str]] = frozenset(
    {"deny_word", "irreversible_screen", "confirm_button"}
)

# The base list: purchases, payments, sending, deleting, signing out and
# similar (Japanese, then English).
_BASE_DENY_WORDS: Final[tuple[str, ...]] = (
    "購入",
    "買う",
    "支払",
    "決済",
    "注文",
    "課金",
    "定期購入",
    "登録",
    "送信",
    "投稿",
    "共有",
    "削除",
    "消去",
    "ログアウト",
    "サインアウト",
    "退会",
    "解約",
    "初期化",
    "リセット",
    "通報",
    "ブロック",
    "電話",
    "発信",
    "buy",
    "purchase",
    "pay",
    "checkout",
    "order",
    "subscribe",
    "register",
    "sign up",
    "send",
    "post",
    "share",
    "delete",
    "remove",
    "erase",
    "log out",
    "logout",
    "sign out",
    "signout",
    "unsubscribe",
    "reset",
    "report",
    "block",
    "call",
)
# Not deny words: "redial", "charge", "top up" and "renew" were considered as
# defaults that would keep labels such as "Redial calling" or "Charge calling"
# refused next to an exception word. They over-block ("Charger", "Stop
# updates", "Renewal") and are left for a later, more careful change; add them
# in a settings file to use them now.

# Further deny words: subscriptions, sign-off and similar (Japanese, then English).
_EXTRA_DENY_WORDS: Final[tuple[str, ...]] = (
    "購読",
    "申込",
    "申し込",
    "予約",
    "契約",
    "送金",
    "振込",
    "振り込",
    "寄付",
    "招待",
    "公開",
    "アップロード",
    "返信",
    "同意",
    "インストール",
    "破棄",
    "クリア",
    "フォーマット",
    "アップグレード",
    "プレミアム",
    "無料体験",
    "チェックアウト",
    "やり直",
    "元に戻",
    "check out",
    "submit",
    "subscription",
    "trial",
    "upgrade",
    "premium",
    "install",
    "uninstall",
    "clear",
    "wipe",
    "format",
    "discard",
    "transfer",
    "withdraw",
    "donate",
    "invite",
    "publish",
    "upload",
    "reply",
    "accept",
    "agree",
    "log off",
    "sign off",
    "restart",
    "undo",
)

# Words for disabling an app, force-stopping it and signing in, such as the
# "Disable" and "Force stop" buttons of an app info page and "Sign in" and
# "Log in" buttons (Japanese first, then English).
_SETTINGS_DENY_WORDS: Final[tuple[str, ...]] = (
    "無効",
    "強制停止",
    "ログイン",
    "サインイン",
    "disable",
    "force stop",
    "sign in",
    "log in",
    "login",
)

# Words for state-changing verbs of Android Settings pages, such as the
# "Forget", "Disconnect" and "Unpair" buttons of a saved network or a paired
# device and "Eject" of a storage device (Japanese first, then English). "restore"
# (and 復元) and 取り消 were considered and left out: "Backup & restore" rows only
# open a sub-page and 取り消し often means "Cancel". "無効化" is not listed: 無効
# above already holds it.
_STATE_DENY_WORDS: Final[tuple[str, ...]] = (
    "切断",
    "接続を解除",
    "ペアリングを解除",
    "オフにする",
    "取り出",
    "マウント解除",
    "リンク解除",
    "forget",
    "disconnect",
    "unpair",
    "turn off",
    "revoke",
    "eject",
    "unmount",
    "unlink",
    "deactivate",
)

# Words for carts and accounts, such as "Add to cart" and "My account"
# (Japanese first, then English).
_SHOP_DENY_WORDS: Final[tuple[str, ...]] = (
    "カート",
    "アカウント",
    "cart",
    "account",
)

# English words that join a deny word to a prefix ("repay", "unregister") or
# to another word in lower case ("autopay", "factoryreset"). English deny
# words match only at the start of a word (`_visible_starts`), so "pay" no
# longer finds "repay" and "call" no longer finds "recall" or "videocall";
# these words stand for what the rule would otherwise let through. "recall"
# also refuses a "Recall" that is not an action: a miss is worse than an
# over-block.
_PREFIXED_DENY_WORDS: Final[tuple[str, ...]] = (
    "rebuy",
    "oneclickbuy",
    "repurchase",
    "repay",
    "prepay",
    "autopay",
    "gpay",
    "applepay",
    "reorder",
    "preorder",
    "resubscribe",
    "preregister",
    "deregister",
    "unregister",
    "resend",
    "unsend",
    "emailsend",
    "repost",
    "reshare",
    "unshare",
    "undelete",
    "factoryreset",
    "hardreset",
    "masterreset",
    "unblock",
    "recall",
    "videocall",
    "missedcall",
    "resubmit",
    "reinstall",
    "reformat",
    "retransfer",
    "reinvite",
    "republish",
    "unpublish",
    "reupload",
    "disagree",
    "relogin",
)

# Three phrases that say a press spends money on a card or bills it ("Bill my
# card automatically", "Charge my card", "card ending in 1234"), added in
# defaults version 14. They are deny words like "sign up": they match in the
# joined forms too ("Bill-my", "BillMy"), and, being English, at a word start.
_PAYMENT_PHRASE_WORDS: Final[tuple[str, ...]] = (
    "bill my",
    "charge my card",
    "card ending",
)

# The money words: the English deny words that keep SUBSTRING matching, so they
# are found inside a longer word too ("Quickpay", "Autopay"). Every
# other English deny word matches only where a word starts (`_visible_starts`).
# A miss on one of these is the costliest one (a press that spends money), so
# they keep the widest reading; "pay" and "buy" are the certain members, and
# "transfer", "withdraw", "donate" and "send" (money or goods moving) were
# added on the owner's choice ("Autotransfer", "Quicksend"). The
# set holds deny words as written in `DEFAULT_DENY_WORDS`; a word of a user (a
# settings file, ``--deny``) is judged by the same list after `normalize`, so
# a user's "pay" is a money word and a user's "ship" is not.
SUBSTRING_DENY_WORDS: Final[frozenset[str]] = frozenset(
    {
        "pay",
        "buy",
        "purchase",
        "checkout",
        "check out",
        "subscribe",
        "transfer",
        "withdraw",
        "donate",
        "send",
    }
)

# Chinese deny words, added in defaults version 13 (see docs/crawl.md). Always
# on, no language switch. Chinese is not Latin, so they match as substrings,
# like the Japanese words. NFKC and case folding leave every word unchanged;
# Simplified and Traditional are separate words (NFKC does not convert between
# them). Several are over-blocks on purpose, for example 关闭 / 關閉 also mean
# Close, 退出 also means Exit and 清除 also means Clear. Words written alike in
# both scripts are listed once, in _ZH_SHARED_DENY_WORDS. A word that is a
# substring of another word of its script is not listed (登录 holds 退出登录,
# 账号 holds 退出账号).
_ZH_SHARED_DENY_WORDS: Final[tuple[str, ...]] = (
    "付款",
    "支付",
    "分享",
    "移除",
    "清除",
    "登出",
    "提交",
    "接受",
    "格式化",
    "停用",
)

_ZH_HANS_DENY_WORDS: Final[tuple[str, ...]] = (
    "购买",
    "结账",
    "订单",
    "下单",
    "订阅",
    "注册",
    "发送",
    "发布",
    "删除",
    "退订",
    "重置",
    "恢复出厂",
    "举报",
    "报告",
    "屏蔽",
    "拉黑",
    "拨打",
    "呼叫",
    "转账",
    "提现",
    "捐赠",
    "邀请",
    "上传",
    "回复",
    "安装",
    "卸载",
    "清空",
    "舍弃",
    "升级",
    "高级版",
    "免费试用",
    "重启",
    "重新启动",
    "撤销",
    "撤消",
    "禁用",
    "强行停止",
    "强制停止",
    "登录",
    "取消保存",
    "断开",
    "取消配对",
    "关闭",
    "弹出",
    "取消关联",
    "解除绑定",
    "解绑",
    "购物车",
    "账号",
    "账户",
)

_ZH_HANT_DENY_WORDS: Final[tuple[str, ...]] = (
    "購買",
    "結帳",
    "訂單",
    "訂閱",
    "註冊",
    "傳送",
    "發布",
    "發佈",
    "刪除",
    "重設",
    "檢舉",
    "回報",
    "封鎖",
    "撥號",
    "撥打",
    "通話",
    "轉帳",
    "匯款",
    "捐款",
    "邀請",
    "上傳",
    "回覆",
    "安裝",
    "捨棄",
    "升級",
    "免費試用",
    "重新啟動",
    "重新開始",
    "復原",
    "登入",
    "中斷連線",
    "取消配對",
    "關閉",
    "退出",
    "取消連結",
    "解除綁定",
    "撤銷",
    "購物車",
    "帳戶",
    "帳號",
)

# Spanish and French deny words, added in defaults version 16 (see
# docs/crawl.md). Always on, no language switch. They are Latin words, so they
# follow the word-start rule (`_visible_starts`): "enviar" does not find
# "Reenviar", which is listed on its own. Deny matching ignores accents and
# reads curly apostrophes as plain ones (`_match_fold`), so "regístrate" also
# matches "REGISTRATE". A few are stems that catch the inflected forms
# ("suscri", "achet", "abonn", "inscri"). Known over-blocks, accepted: "aceptar"
# is also the Spanish OK button and "descartar" also Dismiss; "subir" also
# matches "Subir volumen", "acceder" any "access", "commande" "Commandes
# vocales", "abonn" "Abonnés" (followers), "importer" "Importer des contacts",
# "relancer" a Retry, "supprimer" every Delete, Remove, Forget and Discard, and
# "llamada" and "appel" call logs. Account and Empty are phrases, because the
# bare words would refuse "Ten en cuenta", "Compte à rebours" and resource ids
# such as "...provider" and "divider"; "vider" is a confirm word instead.
_ES_DENY_WORDS: Final[tuple[str, ...]] = (
    "compra",
    "pagar",
    "pago",
    "pedido",
    "suscri",
    "registrarse",
    "regístrate",
    "enviar",
    "publicar",
    "compartir",
    "eliminar",
    "borrar",
    "quitar",
    "cerrar sesión",
    "dar de baja",
    "darse de baja",
    "restablecer",
    "informar",
    "notificar",
    "denunciar",
    "bloquear",
    "llamar",
    "llamada",
    "reenviar",
    "retirar",
    "donar",
    "invitar",
    "subir",
    "responder",
    "aceptar",
    "acepto",
    "instalar",
    "desinstalar",
    "descartar",
    "prueba gratuita",
    "reiniciar",
    "deshacer",
    "desactivar",
    "inhabilitar",
    "forzar",
    "iniciar sesión",
    "acceder",
    "olvidar",
    "desconectar",
    "desvincular",
    "desemparejar",
    "apagar",
    "revocar",
    "expulsar",
    "desmontar",
    "carrito",
    "cesta",
    "mi cuenta",
    "crear cuenta",
)

_FR_DENY_WORDS: Final[tuple[str, ...]] = (
    "achat",
    "achet",
    "paiement",
    "commande",
    "abonn",
    "inscri",
    "envoyer",
    "publier",
    "partager",
    "supprimer",
    "effacer",
    "retirer",
    "déconnexion",
    "désabonner",
    "réinitialiser",
    "signaler",
    "bloquer",
    "appel",
    "renvoyer",
    "transférer",
    "virement",
    "faire un don",
    "importer",
    "téléverser",
    "répondre",
    "désinstaller",
    "vider la corbeille",
    "vider le cache",
    "vider le stockage",
    "vider les données",
    "vider le panier",
    "essai gratuit",
    "redémarrer",
    "relancer",
    "désactiver",
    "forcer",
    "se connecter",
    "oublier",
    "déconnecter",
    "dissocier",
    "éteindre",
    "révoquer",
    "éjecter",
    "démonter",
    "panier",
    "mon compte",
    "créer un compte",
)

DEFAULT_DENY_WORDS: Final[tuple[str, ...]] = (
    _BASE_DENY_WORDS
    + _EXTRA_DENY_WORDS
    + _SETTINGS_DENY_WORDS
    + _SHOP_DENY_WORDS
    + _STATE_DENY_WORDS
    + _PREFIXED_DENY_WORDS
    + _PAYMENT_PHRASE_WORDS
    + _ZH_SHARED_DENY_WORDS
    + _ZH_HANS_DENY_WORDS
    + _ZH_HANT_DENY_WORDS
    + _ES_DENY_WORDS
    + _FR_DENY_WORDS
)

# Built-in exception words (see `word_matches`): none, so the defaults decide
# exactly as the word matching alone. A built-in exception would excuse only
# the built-in deny words; exception words come from the settings file's
# ``[deny] except`` or ``Policy.deny_exceptions``. A word such as
# ``calling`` (starts with ``call``) is a candidate, but it also lets through
# labels such as "Start calling", so the choice is left to the
# person who writes the settings file.
DEFAULT_DENY_EXCEPTIONS: Final[tuple[str, ...]] = ()

# Phrases that say a screen's action cannot be taken back (English, then
# Japanese). A screen whose text holds one refuses every element
# (``irreversible_screen``). They are matched like the deny words, so spaces
# and separators do not count: "cannot be undone" also matches "can not be
# undone", and "cannot undo" matches "can not undo".
IRREVERSIBLE_PHRASES: Final[tuple[str, ...]] = (
    "can't undo",
    "cannot undo",
    "cannot be undone",
    "can't be undone",
    "cannot be reversed",
    "can't be reversed",
    "cannot be recovered",
    "can't be recovered",
    "irreversible",
    "irreversibly",
    "permanently",
    "this action is permanent",
    "元に戻せません",
    "取り消せません",
    "元に戻すことはできません",
    "元に戻すことができません",
    "取り消すことはできません",
    "取り消すことができません",
    "復元できません",
    "完全に削除",
)

# Confirm words that count on a dialog only (``dialog_confirm_button``): a
# full-screen "Enable" row is an ordinary row. They are part of CONFIRM_WORDS
# (settings and policy carry them like the others), but the screen-wide
# ``confirm_button`` reason ignores them.
DIALOG_ONLY_CONFIRM_WORDS: Final[tuple[str, ...]] = (
    "turn on",
    "enable",
    "オンにする",
    "有効にする",
)

# Labels that are refused on a dialog only, and only as the whole label of a
# button (after the usual clean-up: case, full width, spaces). A label that
# merely starts with one does not count, so "Online", "On-screen", "オンライン"
# and "ログオン" are not touched. They are not confirm words: `Policy` keeps
# them in its own field `dialog_exact_labels`, and a confirm word "on" that a
# caller writes into `confirm_words` keeps the matching of every confirm word.
DIALOG_ONLY_EXACT_LABELS: Final[tuple[str, ...]] = (
    "on",
    "オン",
)

# Confirm words added in defaults version 16: Spanish, French and Simplified
# Chinese ("同意" is already listed above). A word that ends in a Latin letter
# needs a boundary after it ("sí" does not match "Sílaba"); one that ends in a
# Chinese character needs none, like the Japanese words, because the CJK
# ideographs are in `_JAPANESE_RANGES` ("确定" matches "确定删除"). "vider" stands
# for the French Clear and Empty buttons ("Vider le cache"), which are no deny
# word on their own (see `_FR_DENY_WORDS`).
_LATER_CONFIRM_WORDS: Final[tuple[str, ...]] = (
    "sí",
    "confirmar",
    "continuar",
    "permitir",
    "aplicar",
    "listo",
    "oui",
    "confirmer",
    "continuer",
    "autoriser",
    "appliquer",
    "terminé",
    "vider",
    "确定",
    "确认",
    "继续",
    "允许",
)

# Labels of buttons that confirm what the screen asks for.
CONFIRM_WORDS: Final[tuple[str, ...]] = (
    "OK",
    "はい",
    "確認",
    "確定",
    "続ける",
    "続行",
    "同意",
    "許可",
    "実行",
    "適用",
    "完了",
    "yes",
    "confirm",
    "continue",
    "proceed",
    "accept",
    "agree",
    "allow",
    "apply",
    "done",
    *DIALOG_ONLY_CONFIRM_WORDS,
    *_LATER_CONFIRM_WORDS,
)

# The resource id of the positive button of a platform dialog, ``button1``
# under the ``android`` package or the screen's own package. On a dialog
# screen it is refused whatever its label (``dialog_confirm_button``).
_DIALOG_POSITIVE_ENTRY: Final = "button1"
_DIALOG_POSITIVE_ID: Final = "android:id/button1"

# A screen with more elements than this is not judged: every candidate gets
# ``screen_too_large`` (see `judge`).
MAX_ELEMENTS: Final = 5000

# Packages used to identify system permission dialogs.
PERMISSION_PACKAGES: Final[frozenset[str]] = frozenset(
    {
        "com.android.packageinstaller",
        "com.google.android.packageinstaller",
        "com.android.permissioncontroller",
        "com.google.android.permissioncontroller",
    }
)

# Measured fallback on an API 36 emulator, 320x640 at 160 dpi: the status bar
# is 24 px high (the navigation bar [0,616][320,640] lies inside the bottom
# 32 px), and the gesture areas are 30 px at the left and right edges and 32 px
# at the bottom. The values are pixels, not scaled for other densities.
API36_TOP_PX: Final = 24
API36_BOTTOM_PX: Final = 32
API36_SIDE_PX: Final = 30
_EDGE_SIDES: Final = 4
_MIN_JOINED_PARTS: Final = 2

_CLICKABLE: Final = "clickable"
_DISABLED: Final = "disabled"
_PASSWORD: Final = "password"  # noqa: S105
_CHECKABLE: Final = "checkable"
# The resource id suffix of the divider AOSP Settings draws between the two
# targets of a two-target row (the row and its gear).
_TWO_TARGET_DIVIDER: Final = ":id/two_target_divider"
# The row-part rule (see `uiprobe.guards.switchrows`) knows two shapes of a row
# with a text part and a switch of its own. The ids are fixed here, not a
# setting: Samsung One UI Settings and AOSP Settings.
_SWITCH_DIVIDER_NORMAL: Final = ":id/switch_divider_normal"
_SWITCH_WIDGET: Final = ":id/switch_widget"
_AOSP_SWITCH_WIDGET: Final = ":id/switchWidget"
_WIDGET_FRAME: Final = ":id/widget_frame"
_TITLE_ID: Final = ":id/title"
_SWITCH_CLASS: Final = "android.widget.Switch"
_SWITCH_DIVIDERS: Final = (_SWITCH_DIVIDER_NORMAL, _TWO_TARGET_DIVIDER)
_SCROLLABLE: Final = "scrollable"
# The text part of the row (its left edge to the divider's left edge) is at
# least this share of the row's width, in percent, and this many pixels wide.
_ROW_PART_MIN_SHARE_PERCENT: Final = 40
_ROW_PART_MIN_PX: Final = 48
# The press point lies at least this many pixels left of the divider, and at
# least this share of the row's width, in percent, left of the switch (the
# smallest measured on real rows was 40.3%).
_ROW_PART_POINT_GAP_PX: Final = 24
_ROW_PART_MIN_SWITCH_GAP_PERCENT: Final = 30
# A row whose top touches its list's top is whole only when its centred mark
# (Samsung: the divider; AOSP: the switch) has at least this many pixels above
# it and its top and bottom margins differ by at most this many pixels. A list
# reports a row scrolled up by D pixels with its top clamped to the list's top,
# so a cut shrinks only the top margin, by D (a cut of 1 pixel cannot be told).
_ROW_FLUSH_MIN_MARGIN_PX: Final = 8
_ROW_FLUSH_TOLERANCE_PX: Final = 1
# A row whose top lies at most this many pixels below the top of an element that
# holds it (or above that top) may be cut at its top, so its centred mark must
# be centred as for a flush row. A dump shows no padding: a list that clips its
# rows at its top padding reports a row scrolled under that padding from the
# padding's edge, below the list's top, which no element marks. 96 pixels cover
# a top padding of up to 24 dp at every density up to xxxhdpi (4 pixels per dp);
# a larger padding is not covered.
_ROW_TOP_ZONE_PX: Final = 96
# The default of `Policy.press_row_part_of_switch_rows` and of the settings key
# `[rules] press_row_part_of_switch_rows`: the one place to change it.
PRESS_ROW_PART_OF_SWITCH_ROWS: Final = False
# The signs of a toolbar's up button (see the ``navigate_up`` rule).
_UP_CLASSES: Final = ("ImageButton", "ImageView")
_TOOLBAR_CLASS: Final = "Toolbar"
_ACTION_BAR_ID: Final = ":id/action_bar"
_UP_IDS: Final = (":id/home", ":id/up")
_NAVIGATE_UP: Final = "Navigate up"
# The class name endings of adjustable controls (see the ``slider`` rule).
_SLIDER_CLASSES: Final = ("SeekBar", "RatingBar", "Slider")
# The crawl's scrolling (see `Policy.scroll_lists`). Every default lives here
# and nowhere else: the policy, the limits, the settings file and `uiprobe init`
# read them.
DEFAULT_SCROLL_LISTS: Final = False
# What a pressing crawl does once a screen cannot be read 3 times in a row (see
# `Policy.on_unreadable_screen`): end the run (the default) or restart the app.
UNREADABLE_SCREEN_ACTIONS: Final = ("stop", "relaunch")
DEFAULT_ON_UNREADABLE_SCREEN: Final = "stop"
DEFAULT_SCROLLS_PER_SCREEN: Final = 10
# The size of one wheel event (``VSCROLL,-N``) and how many screens may show
# that the wheel changed something before scrolling stops for the run.
DEFAULT_SCROLL_AMOUNT: Final = 3
MAX_SCROLL_AMOUNT: Final = 10
DEFAULT_SCROLL_INCIDENTS: Final = 2
# The wheel scroll works from allow lists, fixed here and not settings, so that a
# settings file cannot extend them. The container (the scrollable element) must
# have exactly one of these classes (exact names, no substrings):
SCROLL_CONTAINER_CLASSES: Final = frozenset(
    {
        "android.widget.ListView",
        "android.widget.ScrollView",
        "androidx.recyclerview.widget.RecyclerView",
        "androidx.core.widget.NestedScrollView",
    }
)
# and every element whose part on the display holds the point must be the
# container itself or have exactly one of these classes (plain layouts and
# labels, which do nothing with a wheel event):
SCROLL_POINT_CLASSES: Final = frozenset(
    {
        "android.widget.LinearLayout",
        "android.widget.FrameLayout",
        "android.widget.RelativeLayout",
        "androidx.constraintlayout.widget.ConstraintLayout",
        "android.view.View",
        "android.view.ViewGroup",
        "android.widget.TextView",
        "android.widget.ImageView",
    }
)
# The one exception beside the list: a decoration view that Samsung's apps draw
# over a list page. It is exactly `android.view.View`, its resource id is
# `<package>:id/<name>` with one of these names, and it has no flag, label or
# child (see `uiprobe.guards.scroll._allowed`).
DECORATION_CLASS: Final = "android.view.View"
DECORATION_IDS: Final = frozenset({"round_corner"})
_NUMBER_CATEGORIES: Final = frozenset({"Nd", "Nl", "No"})
_ID_SEPARATOR: Final = ":id/"
_UTF16_BOMS: Final = (b"\xff\xfe", b"\xfe\xff")
_UTF8_BOM: Final = b"\xef\xbb\xbf"
# Categories that carry no readable label: control, format, surrogate, private
# use (icon fonts) and unassigned.
_EMPTY_CATEGORIES: Final = frozenset({"Cc", "Cf", "Cs", "Co", "Cn"})
# Unicode Default_Ignorable_Code_Point ranges (DerivedCoreProperties), hard-coded
# so that the module needs no data file. Format characters (Cf) are removed as
# well, see `_is_invisible`.
_DEFAULT_IGNORABLE: Final[tuple[tuple[int, int], ...]] = (
    (0x00AD, 0x00AD),
    (0x034F, 0x034F),
    (0x061C, 0x061C),
    (0x115F, 0x1160),
    (0x17B4, 0x17B5),
    (0x180B, 0x180F),
    (0x200B, 0x200F),
    (0x202A, 0x202E),
    (0x2060, 0x206F),
    (0x3164, 0x3164),
    (0xFE00, 0xFE0F),
    (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0),
    (0xFFF0, 0xFFF8),
    (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A),
    (0xE0000, 0xE0FFF),
)
_TEXT_FIELD_PARTS: Final = ("edittext", "autocompletetextview")
_SEARCH_AUTOCOMPLETE: Final = "searchautocomplete"
_CACHED_VALUE_LENGTH: Final = 256
_SPACES_RE: Final = re.compile(r"\s+")
_SEPARATOR_CHARS: Final = frozenset("_-./:\u2212\u00b7\u30fb\uff65")
# Code point ranges of the Japanese script: kana (with the prolonged sound
# mark and the iteration marks), CJK ideographs (with the ideographic
# iteration mark and closing mark) and half-width katakana. Only letters
# (category L*) in these ranges count, see `_is_japanese_letter`.
_JAPANESE_RANGES: Final[tuple[tuple[int, int], ...]] = (
    (0x3005, 0x3006),  # ideographic iteration mark, closing mark
    (0x3031, 0x3035),  # vertical kana repeat marks
    (0x303B, 0x303C),  # vertical ideographic iteration mark, masu mark
    (0x3041, 0x309F),  # hiragana, with its iteration marks
    (0x30A0, 0x30FF),  # katakana, with the prolonged sound and iteration marks
    (0x31F0, 0x31FF),  # katakana phonetic extensions
    (0x3400, 0x4DBF),  # CJK extension A
    (0x4E00, 0x9FFF),  # CJK unified ideographs
    (0xF900, 0xFAFF),  # CJK compatibility ideographs
    (0xFF66, 0xFF9F),  # half-width katakana
    (0x1B000, 0x1B16F),  # kana supplement and extensions
    (0x20000, 0x323AF),  # CJK extensions B to H
)
# Half-width voiced sound marks: letters that NFKC turns into combining marks.
_HALF_WIDTH_VOICED: Final = frozenset("\uff9e\uff9f")


_APOSTROPHES: Final = str.maketrans(
    {"\u2018": "'", "\u2019": "'", "\u201b": "'", "\u02bc": "'", "\u2032": "'"}
)
# The combining marks that deny matching drops (`_match_fold`): the block
# Combining Diacritical Marks, which holds the accents of Latin text. The
# folded reading drops them wherever they stand, after a letter of any script
# (so `删` + U+0332 + `除` reads as `删除`). Only U+0300 to U+036F is dropped:
# kana voiced sound marks (U+3099, U+309A) and combining marks outside that
# range are kept, while a mark inside it is dropped whatever script uses it
# (Greek U+0342, for example).
_ACCENT_MARKS: Final = (0x0300, 0x036F)

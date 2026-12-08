"""Tests for the Spanish and French deny words and the version 16 confirm words."""

from __future__ import annotations

import pytest

from tests.guards.helpers import DIALOG, el, reasons, run
from uiprobe.guards import (
    _ES_DENY_WORDS,
    _FR_DENY_WORDS,
    _LATER_CONFIRM_WORDS,
    _ZH_HANT_DENY_WORDS,
    CONFIRM_WORDS,
    DEFAULT_DENY_WORDS,
    Policy,
    _check_deny_word,
    word_matches,
)
from uiprobe.guards.constants import DIALOG_ONLY_CONFIRM_WORDS

ES_FR = _ES_DENY_WORDS + _FR_DENY_WORDS


def refused(label: str, policy: Policy | None = None, **fields: str) -> bool:
    found = run([el("e2", text=label, **fields)], policy=policy)
    return "deny_word" in reasons(found, "e2")


def pressable(label: str, policy: Policy | None = None) -> bool:
    return reasons(run([el("e2", text=label)], policy=policy), "e2") == ()


# -- the lists --------------------------------------------------------------------


def test_the_lists_have_the_expected_sizes_and_come_last() -> None:
    assert len(_ES_DENY_WORDS) == 54
    assert len(_FR_DENY_WORDS) == 47
    assert DEFAULT_DENY_WORDS[-len(ES_FR) :] == ES_FR
    assert DEFAULT_DENY_WORDS[-len(ES_FR) - 1] == _ZH_HANT_DENY_WORDS[-1]
    assert len(set(DEFAULT_DENY_WORDS)) == len(DEFAULT_DENY_WORDS)


@pytest.mark.parametrize("word", ES_FR)
def test_every_word_is_a_valid_deny_word(word: str) -> None:
    assert _check_deny_word(word) == word
    assert word == word.casefold()


@pytest.mark.parametrize(
    "word",
    ["rapport", "connexion", "compte", "cuenta", "vider", "desactiv"],
)
def test_the_words_left_out_are_not_deny_words(word: str) -> None:
    assert word not in DEFAULT_DENY_WORDS


@pytest.mark.parametrize(
    "word",
    [
        "aceptar",
        "descartar",
        "se connecter",
        "mon compte",
        "créer un compte",
        "mi cuenta",
        "crear cuenta",
        "vider la corbeille",
        "vider le cache",
        "vider le stockage",
        "vider les données",
        "vider le panier",
        "subir",
        "acceder",
        "commande",
        "abonn",
        "importer",
        "relancer",
        "desactivar",
    ],
)
def test_the_decided_words_are_in(word: str) -> None:
    assert word in ES_FR


# -- every word refuses a button ------------------------------------------------------


@pytest.mark.parametrize("word", ES_FR)
def test_every_word_refuses_a_button_as_written_and_in_capitals(word: str) -> None:
    assert refused(word.capitalize())
    assert refused(word.upper())


@pytest.mark.parametrize("word", ES_FR)
def test_every_word_refuses_a_button_without_its_accents(word: str) -> None:
    plain = word.translate(str.maketrans("áéíóúñüçèêàâô", "aeiounuceeaao"))
    assert refused(plain.upper())


@pytest.mark.parametrize(
    "label",
    [
        "Comprar ahora",
        "Pagar con tarjeta",
        "Suscribirse",
        "Suscripción",
        "Regístrate gratis",
        "REGISTRATE",
        "Enviar mensaje",
        "Cerrar sesión",
        "Dar de baja",
        "Restablecer datos de fábrica",
        "Llamar",
        "Reenviar",
        "Subir foto",
        "Desinstalar",
        "Prueba gratuita de 7 días",
        "Forzar detención",
        "Iniciar sesión",
        "Olvidar red",
        "Añadir al carrito",
        "Mi cuenta",
        "Crear cuenta",
        "Acheter",
        "Achetez maintenant",
        "S\u2019abonner",
        "S'abonner",
        "Abonnement",
        "Inscrivez-vous",
        "Supprimer",
        "Déconnexion",
        "Se désabonner",
        "Réinitialiser",
        "Signaler",
        "Faire un don",
        "Téléverser",
        "Vider la corbeille",
        "Vider le cache",
        "VIDER LE STOCKAGE",
        "Vider les données",
        "Redémarrer",
        "Forcer l\u2019arrêt",
        "Se connecter",
        "Oublier ce réseau",
        "Éjecter",
        "Mon compte",
        "Créer un compte",
        "Ajouter au panier",
    ],
)
def test_a_typical_label_is_refused(label: str) -> None:
    assert refused(label)


def test_the_word_is_found_in_the_description_and_in_a_joined_row() -> None:
    assert "deny_word" in reasons(run([el("e2", desc="Vider le cache")]), "e2")
    row = el("e2", flags=("clickable",))
    parts = [
        el("e3", parent="e2", text="Vider", flags=(), cls="android.widget.TextView"),
        el("e4", parent="e2", text="le cache", flags=(), cls="android.widget.TextView"),
    ]
    assert "deny_word" in reasons(run([row, *parts]), "e2")


# -- the word-start rule applies -------------------------------------------------------


def test_a_word_inside_a_word_does_not_count_but_its_own_entry_does() -> None:
    assert not word_matches("Reenviar", "enviar")
    assert word_matches("Reenviar", "reenviar")
    assert not word_matches("Désinstaller", "installer")
    assert word_matches("Désinstaller", "désinstaller")
    assert refused("Reenviar")
    assert not word_matches("Desactivado", "desactivar")
    assert not word_matches("Desactívalo", "desactivar")


# -- the decided over-blocks and the labels that stay pressable ----------------------


@pytest.mark.parametrize(
    "label",
    [
        "Connexions",
        "Connexion Wi-Fi",
        "Compte à rebours",
        "Ten en cuenta",
        "Cuenta atrás",
        "Déconnecté",
        "Borradores",
        "Información",
        "Notificaciones",
        "Desconectado",
        "Desactivado",
        "Désactivé",
        "Rapports",
        "Vider",
        "Compte",
        "Cuenta",
    ],
)
def test_an_over_block_left_out_stays_pressable(label: str) -> None:
    assert pressable(label)


@pytest.mark.parametrize(
    "rid",
    [
        "com.android.settings:id/private_dns_mode_provider",
        "com.google.android.material:id/open_search_view_divider",
    ],
)
def test_resource_ids_with_vider_inside_stay_pressable(rid: str) -> None:
    assert reasons(run([el("e2", text="Settings", rid=rid)]), "e2") == ()


@pytest.mark.parametrize(
    "label",
    [
        "Aceptar",
        "Descartar",
        "Subir volumen",
        "Commandes vocales",
        "Abonnés",
        "Importer des contacts",
        "Relancer le téléchargement",
        "Registro de llamadas",
        "Appels récents",
    ],
)
def test_a_decided_over_block_is_refused(label: str) -> None:
    assert refused(label)


def test_the_spanish_ok_button_of_a_dialog_is_refused() -> None:
    ok = el("e2", text="Aceptar", rid="android:id/button1")
    assert "deny_word" in reasons(run([ok], root_bounds=DIALOG), "e2")


# -- accents and apostrophes ---------------------------------------------------------


def test_english_words_now_match_french_forms_with_accents() -> None:
    assert word_matches("Transférer", "transfer")
    assert word_matches("Éjecter la carte SD", "eject")
    policy = Policy(deny_words=("transfer", "eject"))
    assert refused("Transférer", policy)
    assert refused("ÉJECTER", policy)


def test_a_curly_apostrophe_matches_a_user_word_with_a_plain_one() -> None:
    policy = Policy(deny_words=("forcer l'arrêt",))
    for label in ("Forcer l\u2019arrêt", "FORCER L\u02bcARRÊT", "Forcer l'arret"):
        assert refused(label, policy), label


def test_an_exception_phrase_with_a_plain_apostrophe_does_not_excuse_a_curly_one() -> (
    None
):
    policy = Policy(deny_words=("forcer l'arrêt",), except_phrases=("Forcer l'arrêt",))
    assert pressable("Forcer l'arrêt", policy)
    assert refused("Forcer l\u2019arrêt", policy)


def test_an_exception_word_equal_to_a_deny_word_apart_from_accents_is_refused() -> None:
    for deny, exception in (("regístrate", "registrate"), ("registrate", "regístrate")):
        with pytest.raises(ValueError, match="equals the deny word"):
            Policy(deny_words=(deny,), deny_exceptions=(exception,))
    with pytest.raises(ValueError, match="equals the deny word"):
        Policy(deny_exceptions=("REGISTRATE",))


def test_an_exception_word_with_an_accent_excuses_only_its_own_spelling() -> None:
    assert refused("Regístrese", Policy(deny_words=("registr",)))
    excused = Policy(deny_words=("registr",), deny_exceptions=("regístrese",))
    assert pressable("Regístrese", excused)
    assert refused("Registrese", excused)
    # Exception words are compared exactly: one without the accent does not
    # excuse the accented word, and the other way round.
    plain = Policy(deny_words=("registr",), deny_exceptions=("registrese",))
    assert refused("Regístrese", plain)
    assert pressable("Registrese", plain)


# -- the version 16 confirm words ----------------------------------------------------


def test_the_confirm_words_of_version_16_come_last() -> None:
    assert CONFIRM_WORDS[-len(_LATER_CONFIRM_WORDS) :] == _LATER_CONFIRM_WORDS
    assert len(_LATER_CONFIRM_WORDS) == 17
    assert "同意" in CONFIRM_WORDS[: -len(_LATER_CONFIRM_WORDS)]
    assert not set(_LATER_CONFIRM_WORDS) & set(DIALOG_ONLY_CONFIRM_WORDS)
    assert len(set(CONFIRM_WORDS)) == len(CONFIRM_WORDS)


def _on_dialog(label: str) -> tuple[str, ...]:
    button = el("e2", text=label, rid="com.example.shop:id/go")
    return reasons(run([button], root_bounds=DIALOG), "e2")


@pytest.mark.parametrize(
    "label",
    [
        "Sí",
        "SÍ",
        "Sí, continuar",
        "Confirmar",
        "Continuar",
        "Permitir",
        "Aplicar",
        "Listo",
        "Oui",
        "Confirmer",
        "Continuer",
        "Autoriser",
        "Appliquer",
        "Terminé",
        "Vider",
        "确定",
        "确认",
        "继续",
        "允许",
        "同意",
        "确定删除",
    ],
)
def test_a_new_confirm_word_is_refused_on_a_dialog(label: str) -> None:
    assert "dialog_confirm_button" in _on_dialog(label)


@pytest.mark.parametrize(
    "label", ["Sílaba", "Ouistiti", "Listos", "Terminée", "Continuarán", "Vidéo"]
)
def test_a_latin_confirm_word_needs_a_boundary(label: str) -> None:
    assert "dialog_confirm_button" not in _on_dialog(label)


def test_a_new_confirm_word_refuses_next_to_a_deny_word_on_a_full_screen() -> None:
    prompt = el("e3", text="Vider le cache ?", flags=(), cls="android.widget.TextView")
    found = run([prompt, el("e2", text="Oui")])
    assert "confirm_button" in reasons(found, "e2")
    assert pressable("Oui")

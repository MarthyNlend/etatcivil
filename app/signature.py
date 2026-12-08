"""Signature numérique des actes (RG14) et vérification de leur intégrité (RG15).

Principe
--------
1. Le contenu d'un acte (les rubriques imprimées sur l'extrait) est mis sous une forme canonique :
   JSON trié, sans espaces superflus, encodé en UTF-8.
2. Son empreinte SHA-256 est calculée.
3. Le message « empreinte | numéro d'acte | horodatage UTC » est signé par la clé privée Ed25519 de
   l'autorité : l'horodatage est ainsi couvert par la signature et ne peut pas être modifié seul.
4. Le QR code de l'acte transporte le numéro, le jeton aléatoire et l'empreinte du document imprimé.

Un acte est « altéré » si la signature ne correspond plus à l'empreinte et à l'horodatage, si
l'empreinte recalculée diffère de l'empreinte signée (données modifiées hors de l'application), ou si
l'empreinte du document présenté (QR code) diffère de celle de l'acte enregistré (document falsifié ou
périmé par une mention marginale ultérieure).

La clé privée est lue dans le fichier désigné par SIGNATURE_CLE (par défaut instance/cle_signature.pem,
hors du dépôt) ; en démonstration, elle est créée au premier lancement avec les droits 0600.
"""
import base64
import hashlib
import json
import os
from datetime import datetime, timezone

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from flask import current_app

AUTHENTIQUE, ALTERE = "AUTHENTIQUE", "ALTERE"
FORMAT_HORODATAGE = "%Y-%m-%dT%H:%M:%SZ"


# ----------------------------------------------------------------------------
# Clé de l'autorité
# ----------------------------------------------------------------------------
def _creer_cle(chemin):
    cle = Ed25519PrivateKey.generate()
    pem = cle.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    os.makedirs(os.path.dirname(chemin) or ".", exist_ok=True)
    descripteur = os.open(chemin, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)   # jamais lisible par d'autres
    with os.fdopen(descripteur, "wb") as f:
        f.write(pem)
    current_app.logger.warning("Clé de signature des actes créée : %s (à sauvegarder, jamais à versionner).", chemin)
    return cle


def cle_privee():
    cache = current_app.extensions.setdefault("etatcivil.signature", {})
    chemin = current_app.config["SIGNATURE_CLE"]
    if cache.get("chemin") != chemin:
        if os.path.exists(chemin):
            with open(chemin, "rb") as f:
                cle = serialization.load_pem_private_key(f.read(), password=None)
            if not isinstance(cle, Ed25519PrivateKey):
                raise RuntimeError("La clé de signature des actes doit être une clé Ed25519.")
        else:
            cle = _creer_cle(chemin)
        cache.update(chemin=chemin, cle=cle)
    return cache["cle"]


def cle_publique():
    return cle_privee().public_key()


def cle_publique_pem():
    return cle_publique().public_bytes(serialization.Encoding.PEM,
                                       serialization.PublicFormat.SubjectPublicKeyInfo).decode("ascii")


def identifiant_cle(publique=None):
    """Empreinte courte de la clé publique : désigne la clé ayant signé (rotation possible)."""
    brut = (publique or cle_publique()).public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return hashlib.sha256(brut).hexdigest()[:16]


# ----------------------------------------------------------------------------
# Contenu canonique et empreinte
# ----------------------------------------------------------------------------
def _date(d):
    return d.isoformat() if d else None


def _personne(p):
    if p is None:
        return None
    return {"nom": p.nom, "prenoms": p.prenoms, "sexe": p.sexe.name if p.sexe else None,
            "date_naissance": _date(p.date_naissance), "lieu_naissance": p.lieu_naissance}


def contenu_canonique(acte):
    """Rubriques imprimées sur l'extrait d'acte (pdf.py, acte_voir.html), sous forme de dictionnaire."""
    from .models import ActeNaissance, EtatMariage

    demande = acte.demande
    contenu = {"numero_acte": acte.numero_acte, "type": acte.type,
               "date_etablissement": _date(acte.date_etablissement),
               "centre": demande.centre if demande is not None else None,
               "reference_demande": demande.reference if demande is not None else None}
    if isinstance(acte, ActeNaissance):
        e = acte.personne
        contenu.update({
            "personne": _personne(e),
            "heure_naissance": demande.heure_naissance.strftime("%H:%M")
            if demande is not None and getattr(demande, "heure_naissance", None) else None,
            "pere": _personne(e.pere) if e is not None else None,
            "mere": _personne(e.mere) if e is not None else None,
            "declarant": getattr(demande, "declarant_lien", None) if demande is not None else None,
            "mentions": ["DECEDE"] if e is not None and e.est_decede else [],
        })
    else:
        m = acte.mariage
        contenu.update({
            "epoux": _personne(m.epoux), "epouse": _personne(m.epouse),
            "date_celebration": _date(m.date_celebration), "regime": m.regime.name,
            "lieu_celebration": getattr(demande, "lieu_celebration", None) if demande is not None else None,
            "etat": m.etat.name,
            "mentions": [] if m.etat == EtatMariage.EN_COURS else [f"{m.etat.name} {_date(m.date_dissolution)}"],
        })
    return contenu


def empreinte_du_contenu(acte):
    canon = json.dumps(contenu_canonique(acte), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def _message(empreinte, numero_acte, date_signature):
    return f"{empreinte}|{numero_acte}|{date_signature.strftime(FORMAT_HORODATAGE)}".encode("utf-8")


# ----------------------------------------------------------------------------
# Signature et vérification
# ----------------------------------------------------------------------------
def signer_acte(acte):
    """RG14 : empreinte SHA-256 du contenu, signée et horodatée (UTC, à la seconde)."""
    empreinte = empreinte_du_contenu(acte)
    horodatage = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)
    signature = cle_privee().sign(_message(empreinte, acte.numero_acte, horodatage))
    acte.empreinte_sha256 = empreinte
    acte.signature = base64.b64encode(signature).decode("ascii")
    acte.date_signature = horodatage
    acte.cle_signature = identifiant_cle()
    return acte


def verifier_acte(acte, empreinte_presentee=None):
    """Retourne (AUTHENTIQUE | ALTERE, explication). L'explication ne contient aucune donnée personnelle."""
    if not (acte.empreinte_sha256 and acte.signature and acte.date_signature):
        return ALTERE, "L'acte enregistré ne porte pas de signature valide."
    if acte.cle_signature != identifiant_cle():
        return ALTERE, "L'acte n'a pas été signé par la clé de l'autorité."
    try:
        signature = base64.b64decode(acte.signature, validate=True)
        cle_publique().verify(signature, _message(acte.empreinte_sha256, acte.numero_acte, acte.date_signature))
    except (InvalidSignature, ValueError):
        return ALTERE, "La signature ne correspond pas à l'acte enregistré."
    if empreinte_du_contenu(acte) != acte.empreinte_sha256:
        return ALTERE, "Le contenu de l'acte a été modifié après sa signature."
    if empreinte_presentee is not None and empreinte_presentee.lower() != acte.empreinte_sha256:
        return ALTERE, ("Le document présenté ne correspond pas à la version en vigueur de l'acte "
                        "(document modifié, ou version antérieure à une mention marginale).")
    return AUTHENTIQUE, "L'acte est conforme à l'acte enregistré et signé par l'autorité."

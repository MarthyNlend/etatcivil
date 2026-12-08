/* État civil en ligne – comportements d'interface (repris de core.js, version Django).
   Les pages sont rendues par le serveur et fonctionnent sans JavaScript ; ce fichier n'ajoute que
   l'interface : modales, notifications flottantes, formulaires en étapes, menu repliable. */
(() => {
  "use strict";
  const $ = (sel, racine = document) => racine.querySelector(sel);
  const $$ = (sel, racine = document) => Array.from(racine.querySelectorAll(sel));
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  // Icône en SVG en ligne, recopiée de la planche (partials/icones.html, générée depuis app/icones.py) :
  // comme dans les gabarits, l'animation au survol du parent peut ainsi l'atteindre.
  const icone = (nom, classe = "i") => {
    const symbole = document.getElementById(`i-${nom}`);
    return `<svg class="${classe}" viewBox="0 0 24 24" aria-hidden="true" focusable="false">${symbole ? symbole.innerHTML : ""}</svg>`;
  };
  // Rouet compact : les deux bras du symbole de marque.
  const ROUET = '<svg class="rouet" viewBox="0 0 100 100" aria-hidden="true" focusable="false"><g>'
    + '<path class="s1" d="M20.56 67A34 34 0 0 1 74.04 25.96"/><path class="s2" d="M79.44 33A34 34 0 0 1 25.96 74.04"/></g></svg>';

  /* ------------------------------------------- Signalement des erreurs
     Toute erreur JavaScript ou promesse rejetée est transmise au serveur, qui en fait un incident visible
     du super administrateur (app/incidents.py). Au plus 5 signalements distincts par page ; aucune donnée
     saisie n'est envoyée, seulement le message, l'emplacement dans le script et le chemin de la page. */
  const erreursSignalees = new Set();
  function signalerErreur(d) {
    const cle = `${d.message}|${d.source}|${d.ligne}`;
    if (erreursSignalees.has(cle) || erreursSignalees.size >= 5) return;
    erreursSignalees.add(cle);
    try {
      const jeton = document.querySelector('meta[name="csrf-token"]');
      fetch("/incidents/navigateur", {
        method: "POST", keepalive: true, credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": jeton ? jeton.content : "" },
        body: JSON.stringify({ ...d, page: location.pathname }),
      }).catch(() => {});
    } catch (e) { /* signaler une erreur ne doit jamais en provoquer une autre */ }
  }
  window.addEventListener("error", (e) => {
    if (!e.message) return;                    // ressource introuvable (image…) : pas une erreur de script
    const err = e.error || {};
    signalerErreur({ message: String(e.message), source: e.filename || "", ligne: e.lineno || 0, colonne: e.colno || 0,
      type: err.name || "", pile: err.stack ? String(err.stack).slice(0, 4000) : "" });
  });
  window.addEventListener("unhandledrejection", (e) => {
    const r = e.reason || {};
    signalerErreur({ message: `Promesse rejetée : ${r.message || String(e.reason)}`, source: "", ligne: 0, colonne: 0,
      type: r.name || "PromesseRejetee", pile: r.stack ? String(r.stack).slice(0, 4000) : "" });
  });

  /* ------------------------------------------------------------ Modale */
  let modaleOuverte = false;
  const fileToasts = [];

  /** Modale bloquante : refus d'une règle, confirmation d'une action irréversible.
   *  Renvoie une promesse résolue avec la valeur du bouton choisi (false si Échap). */
  function modale({ titre, message = "", html = "", niveau = "INFO", boutons }) {
    return new Promise((resoudre) => {
      const d = document.createElement("dialog");
      d.className = "modale";
      d.setAttribute("aria-labelledby", "modale-titre");
      const nomIcone = { ERREUR: "alerte", SUCCES: "ok", ALERTE: "alerte" }[niveau] || "info";
      boutons = boutons || [{ libelle: "J'ai compris", valeur: true }];
      d.innerHTML = `<div class="modale-corps">
          <div class="modale-icone ${niveau}">${icone(nomIcone)}</div>
          <h2 id="modale-titre">${esc(titre)}</h2>
          ${message ? `<p>${esc(message)}</p>` : ""}${html}
          <div class="boutons">${boutons.map((b, i) =>
            `<button type="button" class="btn ${b.classe || (i === 0 ? "" : "secondaire")}" data-i="${i}">${esc(b.libelle)}</button>`).join("")}</div>
        </div>`;
      document.body.appendChild(d);
      modaleOuverte = true;
      const fermer = (valeur) => {
        d.close();
        d.remove();
        modaleOuverte = false;
        resoudre(valeur);
        viderFileToasts();
      };
      d.addEventListener("cancel", (e) => { e.preventDefault(); fermer(false); });
      $$("[data-i]", d).forEach((b) => b.addEventListener("click", () => fermer(boutons[+b.dataset.i].valeur)));
      d.showModal();
      const premier = $(".boutons .btn", d);
      if (premier) premier.focus();
    });
  }

  function confirmer(titre, message, libelleOk = "Confirmer", danger = false) {
    return modale({ titre, message, niveau: danger ? "ALERTE" : "INFO",
      boutons: [{ libelle: libelleOk, valeur: true, classe: danger ? "danger" : "" }, { libelle: "Annuler", valeur: false }] });
  }

  /* ------------------------------------------------------------ Toasts */
  function toast(titre, message = "", { lien = "", duree = 7000, niveau = "SUCCES" } = {}) {
    if (modaleOuverte) { fileToasts.push([titre, message, { lien, duree, niveau }]); return; }
    const zone = $("#toasts");
    if (!zone) return;
    // Une modale de détail ouverte occupe le premier plan : la zone des notifications y est placée.
    const hote = $("dialog.modale-detail[open]") || document.body;
    if (zone.parentElement !== hote) hote.appendChild(zone);
    const t = document.createElement("div");
    t.className = "toast";
    t.innerHTML = `${icone(niveau === "SUCCES" ? "ok" : "info")}<div class="t-corps"><strong>${esc(titre)}</strong>${esc(message)}
      ${lien ? ` <a href="${esc(lien)}">Voir</a>` : ""}</div>
      <button type="button" class="btn-icone" aria-label="Fermer la notification">${icone("x")}</button>`;
    zone.appendChild(t);
    let minuteur;
    const demarrer = () => { minuteur = setTimeout(() => t.remove(), duree); };
    const suspendre = () => clearTimeout(minuteur);
    t.addEventListener("mouseenter", suspendre);
    t.addEventListener("mouseleave", demarrer);
    t.addEventListener("focusin", suspendre);
    t.addEventListener("focusout", demarrer);
    $("button", t).addEventListener("click", () => t.remove());
    demarrer();
  }
  function viderFileToasts() { while (!modaleOuverte && fileToasts.length) toast(...fileToasts.shift()); }

  /* ------------------------------------------- Formulaires et erreurs */
  function messageValidite(el) {
    const v = el.validity;
    if (v.valid) return "";
    const libelle = ($(`label[for="${el.id}"]`)?.textContent || "Ce champ").replace("*", "").trim();
    if (v.valueMissing) return el.dataset.msgRequis || `Renseignez : ${libelle.toLowerCase()}.`;
    if (v.patternMismatch) return el.dataset.msgFormat || "Le format n'est pas valide.";
    if (v.typeMismatch && el.type === "email") return "Saisissez une adresse e-mail valide, par exemple nom@exemple.cm.";
    if (v.rangeOverflow) return el.dataset.msgMax || "La valeur est trop grande.";
    if (v.rangeUnderflow) return el.dataset.msgMin || "La valeur est trop petite.";
    if (v.tooShort || v.tooLong) return "La longueur n'est pas valide.";
    return el.validationMessage;
  }

  function erreurSousChamp(el, message) {
    const champ = el.closest(".champ") || el.parentElement;
    champ.classList.add("invalide");
    $$(".erreur-champ", champ).forEach((e) => e.remove());
    const id = "err-" + (el.id || el.name || Math.random().toString(36).slice(2)).replace(/\W/g, "-");
    const p = document.createElement("p");
    p.className = "erreur-champ";
    p.id = id;
    p.innerHTML = `${icone("alerte")}<span>${esc(message)}</span>`;
    champ.appendChild(p);
    el.setAttribute("aria-invalid", "true");
    el.setAttribute("aria-describedby", id);
  }

  function validerChamps(conteneur) {
    let premier = null;
    $$("input, select, textarea", conteneur).forEach((el) => {
      if (el.disabled || el.closest("[hidden]") || el.type === "hidden") return;
      const champ = el.closest(".champ");
      if (champ) { champ.classList.remove("invalide"); $$(".erreur-champ", champ).forEach((e) => e.remove()); }
      el.removeAttribute("aria-invalid");
      const msg = messageValidite(el);
      if (msg) { erreurSousChamp(el, msg); premier = premier || el; }
    });
    if (premier) premier.focus();
    return !premier;
  }

  function effacerSiCorrige(el) {
    const champ = el.closest(".champ");
    if (!champ || !champ.classList.contains("invalide")) return;
    const groupe = el.type === "radio" ? $$(`[name="${CSS.escape(el.name)}"]`, champ) : [el];
    if (groupe.some((x) => messageValidite(x))) return;
    $$(".erreur-champ", champ).forEach((x) => x.remove());
    champ.classList.remove("invalide");
    groupe.forEach((x) => { x.removeAttribute("aria-invalid"); x.removeAttribute("aria-describedby"); });
  }

  function activerValidationSortie(form) {
    form.noValidate = true;
    form.addEventListener("input", (e) => effacerSiCorrige(e.target));
    form.addEventListener("change", (e) => effacerSiCorrige(e.target));
    form.addEventListener("focusout", (e) => {
      const el = e.target;
      if (!el.matches("input, select, textarea") || el.type === "radio") return;
      const champ = el.closest(".champ");
      if (!champ) return;
      const msg = messageValidite(el);
      if (msg && (el.value || champ.classList.contains("invalide"))) { erreurSousChamp(el, msg); return; }
      $$(".erreur-champ", champ).forEach((x) => x.remove());
      champ.classList.remove("invalide");
      el.removeAttribute("aria-invalid");
    });
    form.addEventListener("submit", (e) => { if (!validerChamps(form)) e.preventDefault(); });
  }

  /* --------------------------------------------------------- Stepper */
  /** Récapitulatif générique : libellé et valeur de chaque champ renseigné, étape par étape. */
  function recapitulatif(stepper) {
    const blocs = stepper.etapes.slice(0, -1).map((etape, i) => {
      if (etape.hidden === undefined) return "";
      const lignes = [];
      $$("input, select, textarea", etape).forEach((el) => {
        if (!el.name || el.type === "hidden" || el.type === "password" || el.disabled || el.closest("[data-hors-recap]")) return;
        if ((el.type === "radio" || el.type === "checkbox") && !el.checked) return;
        let valeur = el.value;
        if (el.tagName === "SELECT") valeur = el.selectedOptions[0]?.textContent || "";
        if (el.type === "radio" || el.type === "checkbox") valeur = el.closest("label")?.textContent.trim() || valeur;
        if (el.type === "file") valeur = el.files[0]?.name || "";
        if (el.type === "date" && valeur) valeur = valeur.split("-").reverse().join("/");
        if (!valeur) return;
        const groupe = el.closest("fieldset")?.querySelector("legend");
        const libelle = (el.type === "radio" && groupe ? groupe.textContent : $(`label[for="${el.id}"]`, stepper.form)?.textContent) || el.name;
        lignes.push(`<dt>${esc(libelle.trim())}</dt><dd>${esc(valeur)}</dd>`);
      });
      if (!lignes.length) return "";
      return `<div class="recap-bloc"><div class="haut"><strong>${esc(etape.dataset.titre)}</strong>
        <button type="button" class="btn discret compact" data-modifier="${i}">Modifier</button></div>
        <dl class="dl">${lignes.join("")}</dl></div>`;
    });
    return blocs.join("");
  }

  class Stepper {
    /** form contient des <section data-etape data-titre="…">. Brouillon sauvegardé localement. */
    constructor(form) {
      this.form = form;
      form._stepper = this;
      this.etapes = $$("[data-etape]", form);
      this.cle = form.dataset.brouillon || "";
      // L'en-tête d'étapes peut être hors du formulaire (pages publiques : dans l'en-tête lavande).
      const zone = (form.dataset.entete && $(form.dataset.entete)) || form.closest(".stepper-grille") || form.parentElement;
      this.titre = $(".etape-titre", zone);
      this.numero = $(".etape-n", zone);
      this.barre = $(".progression span", zone);
      this.segments = $(".segments", zone);
      this.suivantes = $(".etape-suivantes", zone);
      if (this.segments) this.segments.innerHTML = this.etapes.map(() => "<span></span>").join("");
      this.liste = $(".etapes-liste", zone);
      if (this.liste) {
        this.liste.innerHTML = this.etapes.map((e, i) => `<li><span class="num">${i + 1}</span>${esc(e.dataset.titre)}</li>`).join("");
      }
      this.prec = $("[data-prec]", form);
      this.suiv = $("[data-suiv]", form);
      this.envoi = $("[data-envoi]", form);
      this.prec.addEventListener("click", () => this.aller(this.i - 1));
      this.suiv.addEventListener("click", () => { if (validerChamps(this.etapes[this.i])) this.aller(this.i + 1); });
      form.addEventListener("click", (e) => {
        const m = e.target.closest("[data-modifier]");
        if (m) this.aller(+m.dataset.modifier);
      });
      activerValidationSortie(form);
      // Après un refus du serveur, les valeurs saisies sont déjà dans la page : pas de brouillon.
      if (form.dataset.etapeInitiale === undefined) this.restaurer();
      form.addEventListener("input", () => this.sauver());
      form.addEventListener("submit", () => this.effacerBrouillon());
      this.aller(Math.min(+(form.dataset.etapeInitiale || 0), this.etapes.length - 1), false);
    }
    aller(i, focus = true) {
      if (i < 0 || i >= this.etapes.length) return;
      this.i = i;
      this.etapes.forEach((e, k) => (e.hidden = k !== i));
      const n = this.etapes.length;
      if (this.numero) this.numero.textContent = `Étape ${i + 1} sur ${n}`;
      if (this.titre) this.titre.textContent = this.etapes[i].dataset.titre;
      if (this.barre) this.barre.style.width = `${((i + 1) / n) * 100}%`;
      if (this.segments) $$("span", this.segments).forEach((s, k) => s.classList.toggle("faite", k <= i));
      if (this.suivantes) {
        const reste = this.etapes.slice(i + 1).map((e) => e.dataset.titre.charAt(0).toLowerCase() + e.dataset.titre.slice(1));
        this.suivantes.textContent = reste.length ? ` · ${reste.length > 1 ? "suivantes" : "suivante"} : ${reste.join(", ")}` : "";
      }
      if (this.liste) $$("li", this.liste).forEach((li, k) => {
        li.removeAttribute("aria-current");
        if (k === i) li.setAttribute("aria-current", "step");
        li.classList.toggle("faite", k < i);
      });
      this.prec.hidden = i === 0;
      this.suiv.hidden = i === n - 1;
      if (this.envoi) this.envoi.hidden = i !== n - 1;
      const recap = this.etapes[i].dataset.recap !== undefined && $("[data-recap-zone]", this.etapes[i]);
      if (recap) recap.innerHTML = recapitulatif(this);
      if (focus) {
        const t = this.titre || this.etapes[i];
        t.tabIndex = -1;
        t.focus();
        window.scrollTo({ top: 0 });
      }
    }
    sauver() {
      if (!this.cle) return;
      try {
        const valeurs = {};
        $$("input, select, textarea", this.form).forEach((el) => {
          if (!el.name || el.name === "_csrf" || el.type === "password" || el.type === "file") return;
          if (el.type === "radio" || el.type === "checkbox") { if (el.checked) valeurs[el.name] = el.value; } else valeurs[el.name] = el.value;
        });
        localStorage.setItem(this.cle, JSON.stringify(valeurs));
      } catch (e) { /* stockage indisponible */ }
    }
    restaurer() {
      if (!this.cle) return;
      let valeurs = null;
      try { valeurs = JSON.parse(localStorage.getItem(this.cle) || "null"); } catch (e) { /* ignoré */ }
      if (!valeurs) return;
      Object.entries(valeurs).forEach(([nom, v]) => {
        $$(`[name="${CSS.escape(nom)}"]`, this.form).forEach((el) => {
          if (el.type === "radio" || el.type === "checkbox") el.checked = el.value === v;
          else if (!el.readOnly && el.type !== "file") el.value = v;
        });
      });
      const info = $("[data-info-brouillon]");
      if (info) info.hidden = false;
    }
    effacerBrouillon() { try { localStorage.removeItem(this.cle); } catch (e) { /* ignoré */ } }
  }

  /* --------------------------------------------------------- Divers */
  async function copier(texte, bouton) {
    try {
      await navigator.clipboard.writeText(texte);
    } catch (e) {
      const t = document.createElement("textarea");
      t.value = texte; document.body.appendChild(t); t.select(); document.execCommand("copy"); t.remove();
    }
    if (bouton) { const a = bouton.innerHTML; bouton.innerHTML = icone("ok") + "Copié"; setTimeout(() => (bouton.innerHTML = a), 2000); }
  }

  /* Menu repliable (agent, administrateur) */
  function initMenu() {
    const btn = $(".btn-menu"), nav = $(".nav-laterale"), voile = $(".voile");
    if (!btn || !nav || !voile) return;
    const basculer = (ouvrir) => {
      nav.classList.toggle("ouverte", ouvrir);
      voile.hidden = !ouvrir;
      btn.setAttribute("aria-expanded", ouvrir);
      if (ouvrir) $("a", nav).focus(); else btn.focus();
    };
    btn.addEventListener("click", () => basculer(!nav.classList.contains("ouverte")));
    voile.addEventListener("click", () => basculer(false));
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && nav.classList.contains("ouverte")) basculer(false); });
  }

  /** Messages transmis par le serveur : notifications flottantes et modale de refus d'une règle. */
  function messagesServeur() {
    const bloc = $("#messages-serveur");
    if (!bloc) return;
    let donnees = {};
    try { donnees = JSON.parse(bloc.textContent); } catch (e) { return; }
    (donnees.toasts || []).forEach((t) => toast(t.titre, t.message || "", { niveau: t.niveau || "SUCCES" }));
    if (donnees.modale) {
      const m = donnees.modale;
      const html = m.marche_a_suivre
        ? `<div class="encadre"><strong>Marche à suivre</strong><p class="petit" style="margin:4px 0 0">${esc(m.marche_a_suivre)}</p></div>` : "";
      modale({ titre: m.titre, message: m.detail || "", html, niveau: m.niveau || "ERREUR" });
    }
  }

  /** Détail rendu par le serveur dans un <dialog open> : rouvert en modale (arrière-plan, focus piégé, Échap).
   *  À la fermeture, l'adresse revient à la liste sans « sel », pour qu'un rafraîchissement ne la rouvre pas. */
  function initModaleDetail() {
    const d = $("dialog[data-modale-detail]");
    if (!d || typeof d.showModal !== "function") return;
    if (d.open) d.close();
    d.showModal();
    d.addEventListener("close", () => {
      const ligne = $('.tableau tbody tr[aria-selected="true"] a.lien-ligne');
      $$('[aria-selected="true"]').forEach((el) => el.removeAttribute("aria-selected"));
      const zone = $("#toasts", d);
      if (zone) document.body.appendChild(zone);
      if (d.dataset.urlFermeture) history.replaceState(history.state, "", d.dataset.urlFermeture);
      if (ligne) ligne.focus({ preventScroll: true });       // le focus revient à la ligne consultée
    });
    $$("[data-fermer-modale]", d).forEach((b) => b.addEventListener("click", (e) => { e.preventDefault(); d.close(); }));
    // Clic sur l'arrière-plan : la cible est alors le dialogue lui-même, jamais son contenu.
    d.addEventListener("click", (e) => { if (e.target === d) d.close(); });
  }

  /* ------------------------------------------------ Indicateurs de chargement */
  /* Rendu serveur : l'attente survient à l'envoi d'un formulaire et au changement de page. Écouté sur le
   * document, donc après les gestionnaires propres au formulaire (validation, confirmation, étapes) :
   * un envoi qu'ils ont annulé (defaultPrevented) n'affiche rien. */
  const BOUTONS_ENVOI = 'button[type="submit"], button:not([type]), input[type="submit"]';
  let minuteurBarre;

  function barreChargement(active) {
    document.documentElement.classList.toggle("navigation-en-cours", active);
    clearTimeout(minuteurBarre);
    // Filet de sécurité : une réponse qui ne change pas de page (téléchargement) ne fige pas la barre.
    if (active) minuteurBarre = setTimeout(() => barreChargement(false), 15000);
  }

  function annoncer(texte) {
    const zone = $("#annonce-chargement");
    if (zone) zone.textContent = texte;
  }

  function marquerEnvoi(form, submitter) {
    form.dataset.envoiEnCours = "1";
    form.setAttribute("aria-busy", "true");
    const boutons = $$(BOUTONS_ENVOI, form);
    const cible = submitter || boutons[0];
    const libelle = (cible && cible.dataset.chargement)
      || ((form.method || "get").toLowerCase() === "post" ? "Envoi en cours…" : "Chargement…");
    boutons.forEach((b) => {
      // Ni « disabled » (le bouton ne serait plus transmis avec le formulaire) ni saut de mise en page.
      b.setAttribute("aria-disabled", "true");
      b.style.minWidth = `${b.offsetWidth}px`;
    });
    if (cible && cible.tagName === "BUTTON") {
      cible.dataset.contenuInitial = cible.innerHTML;
      cible.classList.add("en-cours");
      const iconeSeule = cible.classList.contains("compact") && cible.hasAttribute("aria-label");
      cible.innerHTML = `${ROUET}${iconeSeule ? "" : esc(libelle)}`;
    }
    annoncer(libelle);
    barreChargement(true);
    // Connexion : au-delà de 500 ms, l'écran de démarrage prend le relais (« Chargement de votre espace… »).
    if (form.hasAttribute("data-ecran-demarrage")) {
      minuteurDemarrage = setTimeout(() => ecranDemarrage(true), 500);
    }
  }

  /* ------------------------------------------------- Écran de démarrage
     Premier affichage de la session sur téléphone : la classe « demarrage » est posée par le script en
     tête de page (base.html), avant le premier rendu, pour éviter tout clignotement du contenu. */
  let minuteurDemarrage = null;
  const DUREE_DEMARRAGE = 1800;          // intro du logo (1,1 s) puis libellé (1,4 s + fondu)

  function ecranDemarrage(actif) {
    const ecran = $("#ecran-demarrage");
    if (!ecran) return;
    clearTimeout(minuteurDemarrage);
    if (actif) {
      ecran.classList.remove("sortie");
      ecran.classList.add("visible");
      annoncer("Chargement de votre espace…");
    } else {
      ecran.classList.remove("visible");
      document.documentElement.classList.remove("demarrage");
    }
  }

  function initEcranDemarrage() {
    const racine = document.documentElement;
    if (!racine.classList.contains("demarrage")) return;
    annoncer("Chargement…");
    setTimeout(() => {
      const ecran = $("#ecran-demarrage");
      if (ecran) ecran.classList.add("sortie");
      setTimeout(() => {
        racine.classList.remove("demarrage");
        if (ecran) ecran.classList.remove("sortie");
        annoncer("");
      }, 300);
    }, DUREE_DEMARRAGE);
  }

  function reinitialiserChargement() {
    $$("form[data-envoi-en-cours]").forEach((form) => {
      delete form.dataset.envoiEnCours;
      form.removeAttribute("aria-busy");
      $$(BOUTONS_ENVOI, form).forEach((b) => {
        b.removeAttribute("aria-disabled");
        b.style.minWidth = "";
        if (b.dataset.contenuInitial !== undefined) {
          b.innerHTML = b.dataset.contenuInitial;
          delete b.dataset.contenuInitial;
          b.classList.remove("en-cours");
        }
      });
    });
    annoncer("");
    barreChargement(false);
    ecranDemarrage(false);
  }

  function initChargement() {
    document.addEventListener("submit", (e) => {
      const form = e.target;
      if (form.dataset.envoiEnCours === "1") { e.preventDefault(); return; }     // double envoi bloqué
      if (e.defaultPrevented || form.hasAttribute("data-sans-chargement")) return;
      marquerEnvoi(form, e.submitter);
    });
    document.addEventListener("click", (e) => {
      const a = e.target.closest("a[href]");
      if (!a || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      if ((a.target && a.target !== "_self") || a.hasAttribute("download") || a.hasAttribute("data-sans-chargement")) return;
      const href = a.getAttribute("href");
      if (!href || href.startsWith("#") || /^(mailto|tel|javascript):/i.test(href)) return;
      const url = new URL(a.href, location.href);
      if (url.origin !== location.origin) return;
      if (url.pathname === location.pathname && url.search === location.search && url.hash) return;   // ancre
      barreChargement(true);
    });
    // Retour arrière : la page restaurée depuis le cache du navigateur ne doit pas rester « en cours ».
    window.addEventListener("pageshow", (e) => { if (e.persisted) reinitialiserChargement(); });
  }

  document.addEventListener("DOMContentLoaded", () => {
    initMenu();
    initEcranDemarrage();
    initChargement();
    initModaleDetail();
    $$("form[data-etapes]").forEach((f) => new Stepper(f));
    $$("form[data-valider]").forEach(activerValidationSortie);
    $$("[data-afficher-mdp]").forEach((b) => b.addEventListener("click", () => {
      const input = b.parentElement.querySelector("input");
      const visible = input.type === "text";
      input.type = visible ? "password" : "text";
      b.setAttribute("aria-label", visible ? "Afficher le mot de passe" : "Masquer le mot de passe");
      b.innerHTML = icone(visible ? "oeil" : "oeil-barre");
    }));
    $$("[data-copier]").forEach((b) => b.addEventListener("click", () => copier(b.dataset.copier, b)));
    // Comptes de démonstration : remplit le formulaire de connexion.
    $$("[data-remplir]").forEach((b) => b.addEventListener("click", () => {
      const [login, mdp] = b.dataset.remplir.split("|");
      $("#login").value = login;
      $("#mot_de_passe").value = mdp;
      $("#mot_de_passe").focus();
    }));
    // Une case à cocher active un bouton (« J'ai noté mon mot de passe », « document vérifié »…).
    $$("[data-active-avec]").forEach((el) => {
      const caseACocher = $(el.dataset.activeAvec);
      if (!caseACocher) return;
      const maj = () => {
        const actif = caseACocher.checked;
        if (el.tagName === "A") { el.setAttribute("aria-disabled", String(!actif)); el.classList.toggle("inactif", !actif); }
        else el.disabled = !actif;
      };
      caseACocher.addEventListener("change", maj);
      maj();
      if (el.tagName === "A") el.addEventListener("click", (e) => { if (!caseACocher.checked) e.preventDefault(); });
    });
    // Actions irréversibles : confirmation dans une modale avant l'envoi du formulaire.
    $$("form[data-confirmer]").forEach((f) => f.addEventListener("submit", async (e) => {
      if (f.dataset.confirme === "1") return;
      e.preventDefault();
      const ok = await confirmer(f.dataset.confirmer, f.dataset.confirmerDetail || "", f.dataset.confirmerOk || "Confirmer",
        f.dataset.confirmerDanger !== undefined);
      if (ok) { f.dataset.confirme = "1"; f.requestSubmit(e.submitter); }
    }));
    // Tableaux : toute la ligne mène au dossier (le lien de la première cellule reste la cible accessible).
    $$(".tableau tbody tr").forEach((tr) => {
      const lien = $("a.lien-ligne", tr);
      if (lien) tr.addEventListener("click", (e) => {
        if (e.target.closest("a, button, form, input")) return;
        barreChargement(true);
        location.href = lien.href;
      });
    });
    $$("[data-imprimer]").forEach((b) => b.addEventListener("click", () => window.print()));
    // Liste déroulante qui recharge la page (choix de la demande, filtres) : le bouton reste pour le mode sans script.
    $$("form[data-soumettre-au-changement]").forEach((f) => f.addEventListener("change", () => {
      barreChargement(true);                 // submit() ne déclenche pas l'événement « submit »
      f.submit();
    }));
    // Pièce jointe : affiche le nom du fichier choisi.
    $$("input[type=file][data-nom-fichier]").forEach((input) => input.addEventListener("change", () => {
      const cible = $(input.dataset.nomFichier);
      if (cible) cible.textContent = input.files[0] ? input.files[0].name : "";
    }));
    messagesServeur();
  });

  window.EC = { $, $$, esc, icone, modale, confirmer, toast, validerChamps, Stepper, copier, barreChargement };
})();

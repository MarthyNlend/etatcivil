/* Comportements d'interface (JavaScript natif, sans dépendance) */
document.addEventListener("DOMContentLoaded", () => {

  /* ---------- assistant en étapes ---------- */
  document.querySelectorAll("form[data-stepper]").forEach((form) => {
    const etapes = [...form.querySelectorAll(".step")];
    const barre = form.querySelector(".progres");
    const info = form.querySelector(".etape-info") || document.querySelector(".etape-info");
    const prec = form.querySelector("[data-precedent]");
    const suiv = form.querySelector("[data-suivant]");
    const envoi = form.querySelector("[data-envoyer]");
    const recap = form.querySelector("[data-recap]");
    let courante = Math.min(parseInt(form.dataset.start || "0", 10), etapes.length - 1);

    etapes.forEach(() => barre.appendChild(document.createElement("i")));

    const valeur = (champ) => {
      if (champ.type === "radio") return champ.checked ? (champ.dataset.texte || champ.value) : null;
      if (champ.type === "checkbox") return champ.checked ? "Oui" : null;
      if (champ.tagName === "SELECT") return champ.value ? champ.options[champ.selectedIndex].text : "";
      if (champ.type === "date" && champ.value) return champ.value.split("-").reverse().join("/");
      return champ.value;
    };

    const construireRecap = () => {
      if (!recap) return;
      recap.innerHTML = "";
      etapes.slice(0, -1).forEach((etape) => {
        const lignes = [];
        etape.querySelectorAll("[data-label]").forEach((c) => {
          const v = valeur(c);
          if (v !== null && v !== "") lignes.push([c.dataset.label, v]);
        });
        if (!lignes.length) return;
        const bloc = document.createElement("div");
        bloc.className = "bloc";
        const titre = document.createElement("h3");
        titre.style.margin = "12px 0 2px";
        titre.textContent = etape.dataset.titre || "";
        bloc.appendChild(titre);
        lignes.forEach(([l, v]) => {
          const li = document.createElement("div");
          li.className = "ligne";
          const dt = document.createElement("dt"); dt.textContent = l;
          const dd = document.createElement("dd"); dd.textContent = v;
          li.append(dt, dd);
          bloc.appendChild(li);
        });
        recap.appendChild(bloc);
      });
    };

    const afficher = () => {
      etapes.forEach((e, i) => e.classList.toggle("actif", i === courante));
      barre.querySelectorAll("i").forEach((b, i) => b.classList.toggle("fait", i <= courante));
      info.textContent = `Étape ${courante + 1} sur ${etapes.length} · ${etapes[courante].dataset.titre || ""}`;
      prec.style.visibility = courante === 0 ? "hidden" : "visible";
      const derniere = courante === etapes.length - 1;
      suiv.style.display = derniere ? "none" : "";
      envoi.style.display = derniere ? "" : "none";
      if (derniere) construireRecap();
      window.scrollTo({ top: 0, behavior: "smooth" });
    };

    const valide = () => {
      for (const c of etapes[courante].querySelectorAll("input, select, textarea")) {
        if (!c.checkValidity()) { c.reportValidity(); return false; }
      }
      return true;
    };

    suiv.addEventListener("click", () => { if (valide()) { courante++; afficher(); } });
    prec.addEventListener("click", () => { if (courante > 0) { courante--; afficher(); } });
    form.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && e.target.tagName !== "TEXTAREA" && courante < etapes.length - 1) {
        e.preventDefault(); suiv.click();
      }
    });
    afficher();
  });

  /* ---------- copier dans le presse-papiers ---------- */
  document.querySelectorAll("[data-copy]").forEach((b) => {
    b.addEventListener("click", async () => {
      const texte = b.dataset.copy;
      try { await navigator.clipboard.writeText(texte); }
      catch (e) {
        const t = document.createElement("textarea"); t.value = texte; document.body.appendChild(t);
        t.select(); document.execCommand("copy"); t.remove();
      }
      const ancien = b.innerHTML;
      b.textContent = "Copié";
      setTimeout(() => (b.innerHTML = ancien), 1400);
    });
  });

  /* ---------- bouton activé par une case à cocher ---------- */
  document.querySelectorAll("[data-active-avec]").forEach((b) => {
    const c = document.querySelector(b.dataset.activeAvec);
    const maj = () => { b.classList.toggle("disabled", !c.checked); b.setAttribute("aria-disabled", String(!c.checked)); };
    b.addEventListener("click", (e) => { if (!c.checked) e.preventDefault(); });
    c.addEventListener("change", maj); maj();
  });

  /* ---------- afficher / masquer le mot de passe ---------- */
  document.querySelectorAll("[data-oeil]").forEach((b) => {
    b.addEventListener("click", () => {
      const champ = document.querySelector(b.dataset.oeil);
      champ.type = champ.type === "password" ? "text" : "password";
    });
  });

  /* ---------- remplissage rapide (comptes de démonstration) ---------- */
  document.querySelectorAll("[data-remplir]").forEach((b) => {
    b.addEventListener("click", () => {
      const [login, mdp] = b.dataset.remplir.split("|");
      document.querySelector("#login").value = login;
      document.querySelector("#mot_de_passe").value = mdp;
    });
  });

  /* ---------- feuille modale ---------- */
  document.querySelectorAll("[data-ouvrir]").forEach((b) => {
    b.addEventListener("click", (e) => { e.preventDefault(); document.querySelector(b.dataset.ouvrir).classList.add("ouvert"); });
  });
  document.querySelectorAll(".sheet-fond").forEach((f) => {
    f.addEventListener("click", (e) => { if (e.target === f || e.target.closest("[data-fermer]")) f.classList.remove("ouvert"); });
  });

  /* ---------- choix d'un créneau ---------- */
  const libelle = document.querySelector("#libelle-confirmer");
  document.querySelectorAll(".creneaux input[name=creneau_id]").forEach((r) => {
    r.addEventListener("change", () => {
      if (libelle) libelle.textContent = `Confirmer le ${r.dataset.jour} à ${r.dataset.heure}`;
      document.querySelector("#btn-confirmer").disabled = false;
    });
  });

  /* ---------- confirmation avant une action sensible ---------- */
  document.querySelectorAll("form[data-confirmer]").forEach((f) => {
    f.addEventListener("submit", (e) => { if (!window.confirm(f.dataset.confirmer)) e.preventDefault(); });
  });

  /* ---------- fermeture des messages ---------- */
  document.querySelectorAll(".flash").forEach((m) => setTimeout(() => { m.style.display = "none"; }, 9000));
});

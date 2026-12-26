// Administration : thème clair par défaut (chacun peut ensuite choisir le sien).
try { if (!localStorage.getItem("theme")) localStorage.setItem("theme", "light"); } catch (e) { /* stockage indisponible */ }

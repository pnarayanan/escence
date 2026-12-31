(() => {
  const dialog = document.getElementById("auth-dialog");
  if (!dialog) {
    return;
  }
  const eyebrow = document.getElementById("auth-dialog-eyebrow");
  const title = document.getElementById("auth-dialog-title");
  const copy = document.getElementById("auth-dialog-copy");
  const continueLinks = Array.from(dialog.querySelectorAll("[data-auth-continue]"));
  const termsRow = document.getElementById("auth-terms-row");
  const termsCheckbox = document.getElementById("auth-terms-checkbox");
  const termsError = document.getElementById("auth-terms-error");
  if (!eyebrow || !title || !copy || !continueLinks.length) {
    return;
  }
  let currentIntent = "login";

  fetch("/auth/providers")
    .then((response) => (response.ok ? response.json() : null))
    .then((providers) => {
      if (!providers) return;
      dialog.querySelectorAll(".apple-auth-option").forEach((button) => {
        button.hidden = !providers.apple;
      });
    })
    .catch(() => {});

  const landingHosts = new Set(["escence.app", "www.escence.app"]);
  const port = window.location.port;
  const localPort = port && port !== "80" && port !== "443";
  let authBase = "";
  if (landingHosts.has(window.location.hostname)) {
    authBase = localPort
      ? `${window.location.protocol}//127.0.0.1:${port}`
      : "https://app.escence.app";
  }

  function updateContinueHref() {
    const accepted =
      currentIntent === "signup" && termsCheckbox && termsCheckbox.checked;
    for (const link of continueLinks) {
      const path = link.dataset.authProvider === "apple" ? "/auth/apple" : "/auth/login";
      link.href = `${authBase}${path}${accepted ? "?terms=1" : ""}`;
    }
  }
  updateContinueHref();

  const content = {
    login: {
      eyebrow: "Welcome back",
      title: "Log in to Escence",
      copy: "Use your Google account to continue.",
    },
    signup: {
      eyebrow: "Private beta",
      title: "Sign up for Escence",
      copy: "Continue with the Google account that received your invite.",
    },
  };

  function openDialog(intent) {
    currentIntent = intent === "signup" ? "signup" : "login";
    const chosen = content[currentIntent] || content.login;
    eyebrow.textContent = chosen.eyebrow;
    title.textContent = chosen.title;
    copy.textContent = chosen.copy;
    if (termsRow && termsCheckbox && termsError) {
      termsRow.hidden = currentIntent !== "signup";
      termsError.hidden = true;
      if (currentIntent === "signup") {
        termsCheckbox.checked = false;
      }
    }
    updateContinueHref();
    if (typeof dialog.showModal === "function") {
      dialog.showModal();
    } else {
      dialog.setAttribute("open", "");
    }
  }

  function closeDialog() {
    if (typeof dialog.close === "function") {
      dialog.close();
    } else {
      dialog.removeAttribute("open");
    }
  }

  document.querySelectorAll("[data-auth-intent]").forEach((trigger) => {
    trigger.addEventListener("click", (event) => {
      event.preventDefault();
      openDialog(trigger.dataset.authIntent);
    });
  });

  for (const link of continueLinks) {
    link.addEventListener("click", (event) => {
      if (
        currentIntent === "signup" &&
        termsCheckbox &&
        termsError &&
        !termsCheckbox.checked
      ) {
        event.preventDefault();
        termsError.hidden = false;
        termsCheckbox.focus();
        return;
      }
      updateContinueHref();
    });
  }

  if (termsCheckbox && termsError) {
    termsCheckbox.addEventListener("change", () => {
      if (termsCheckbox.checked) {
        termsError.hidden = true;
      }
      updateContinueHref();
    });
  }

  dialog.querySelectorAll("[data-close-auth]").forEach((closeButton) => {
    closeButton.addEventListener("click", closeDialog);
  });

  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) {
      closeDialog();
    }
  });
})();

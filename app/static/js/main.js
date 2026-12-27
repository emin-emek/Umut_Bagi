// Umut Bağı Platformu - İstemci Tarafı JavaScript Mantığı

function getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") : "";
}

function setCsrfToken(token) {
    if (!token) return;
    const meta = document.querySelector('meta[name="csrf-token"]');
    if (meta) meta.setAttribute("content", token);
}

async function syncServerSession() {
    try {
        const response = await fetch("/api/auth/me");
        if (response.ok) {
            const data = await response.json();
            if (data.user) {
                localStorage.setItem("user", JSON.stringify(data.user));
                return data.user;
            }
        } else if (response.status === 401) {
            localStorage.removeItem("user");
            return null;
        }
    } catch (err) {
        // Ağ hatasında yerel görünümü koru
    }
    return getLoggedInUser();
}

document.addEventListener("DOMContentLoaded", async () => {
    // Mobil Menü Yönetimi
    const menuToggle = document.getElementById("menu-toggle");
    const navLinks = document.getElementById("nav-links");

    if (menuToggle && navLinks) {
        menuToggle.addEventListener("click", () => {
            menuToggle.setAttribute("aria-expanded", String(navLinks.classList.toggle("active")));
        });
    }

    await syncServerSession();
    updateAuthUI();
    loadHomeListings();

    if (window.location.pathname === "/listings-view") {
        await loadListings();
        setupListingForm();
        setupVerificationForm();
        setupVoiceAssistant();
    }

    if (window.location.pathname.includes("/auth/view") || window.location.pathname.includes("/auth")) {
        setupAuthForms();
        setupTwoFactorForm();
        setupVoiceRegistration();
    }
});

// --- AÇILIR PENCERELERDE KLAVYE VE EKRAN OKUYUCU DESTEĞİ ---
// Pencereler kendi kodlarıyla (style.display / pointerEvents) açılıp kapanır; burada yalnızca durum değişimi izlenir:
// açılınca arka plan "inert" yapılır ve odak pencereye taşınır, kapanınca odak pencereyi açan öğeye döner.
function setupDialogAccessibility() {
    const openDialogs = []; // En son açılan pencere sonda
    const isOpen = dialog => dialog.style.display !== "none" && dialog.style.pointerEvents !== "none";

    function isolate(dialog) {
        const isolated = [];
        for (let node = dialog; node !== document.body; node = node.parentElement) {
            for (const sibling of node.parentElement.children) {
                // Bildirimler ve erişilebilirlik menüsü pencere açıkken de kullanılabilir kalır
                if (sibling === node || sibling.inert || sibling.matches("#toast-container, #a11y-widget, script, style")) continue;
                sibling.inert = true;
                isolated.push(sibling);
            }
        }
        return isolated;
    }

    function handleOpen(dialog) {
        const active = document.activeElement;
        // Bir pencereden diğerine geçildiyse ilk pencereyi açan öğeyi koru
        const parent = openDialogs.find(entry => entry.dialog.contains(active));
        const opener = parent ? parent.opener : active;
        openDialogs.push({ dialog, opener, isolated: isolate(dialog) });
        (dialog.querySelector("[data-modal-focus]") || dialog).focus({ preventScroll: true });
    }

    function handleClose(entry) {
        openDialogs.splice(openDialogs.indexOf(entry), 1);
        entry.isolated.forEach(el => { el.inert = false; });
        const top = openDialogs[openDialogs.length - 1];
        if (top) {
            // Kalan pencerenin arka planı, kapanan pencere tarafından ayrılmış olabilir
            top.isolated.push(...isolate(top.dialog));
            return;
        }
        const canFocus = entry.opener && entry.opener.isConnected && entry.opener.getClientRects().length > 0;
        const target = canFocus && entry.opener !== document.body ? entry.opener : document.getElementById("main-content");
        if (target) target.focus({ preventScroll: true });
    }

    const observer = new MutationObserver(records => {
        const dialogs = new Set(records.map(record => record.target));
        // Önce kapananlar işlenir; aynı anda açılan pencere böylece odağı geri kaybetmez
        dialogs.forEach(dialog => {
            const entry = openDialogs.find(item => item.dialog === dialog);
            if (entry && !isOpen(dialog)) handleClose(entry);
        });
        dialogs.forEach(dialog => {
            if (isOpen(dialog) && !openDialogs.some(item => item.dialog === dialog)) handleOpen(dialog);
        });
    });

    document.querySelectorAll('[role="dialog"]').forEach(dialog => {
        dialog.tabIndex = -1;
        observer.observe(dialog, { attributes: true, attributeFilter: ["style"] });
    });

    document.addEventListener("keydown", (e) => {
        if (e.key !== "Escape" || e.isComposing || e.defaultPrevented) return;

        const a11yMenu = document.getElementById("a11y-menu");
        if (a11yMenu && a11yMenu.classList.contains("active")) {
            document.getElementById("a11y-close").click();
            return;
        }
        const top = openDialogs[openDialogs.length - 1];
        const closeButton = top && top.dialog.querySelector("[data-modal-close]");
        if (closeButton) closeButton.click();
    });
}

document.addEventListener("DOMContentLoaded", setupDialogAccessibility);

// --- TOAST BİLDİRİM SİSTEMİ (XSS Korumalı) ---
// Hata, kişi kapatana veya yeni bir sonuç gelene kadar kalır; yavaş okuyan da yetişsin
const TOAST_DURATIONS = { success: 6000, warning: 10000 };

function showToast(message, type = "success") {
    const container = document.getElementById("toast-container");
    if (!container) return;
    if (type !== "warning") container.querySelectorAll(".toast.danger").forEach(old => old.remove());
    const previousFocus = document.activeElement;

    const toast = document.createElement("div");
    toast.className = `toast ${type}`;

    let iconClass = "fa-solid fa-circle-check";
    if (type === "danger") {
        iconClass = "fa-solid fa-circle-xmark";
    } else if (type === "warning") {
        iconClass = "fa-solid fa-circle-exclamation";
    }

    const iconEl = document.createElement("i");
    iconEl.className = iconClass;
    iconEl.setAttribute("aria-hidden", "true");

    const spanEl = document.createElement("span");
    spanEl.className = "toast-message";
    spanEl.textContent = String(message || "");

    toast.appendChild(iconEl);
    toast.appendChild(spanEl);
    container.appendChild(toast);

    if (type === "danger") {
        const closeEl = document.createElement("button");
        closeEl.type = "button";
        closeEl.className = "icon-btn";
        closeEl.setAttribute("aria-label", "Bildirimi kapat");
        closeEl.innerHTML = '<i class="fa-solid fa-xmark" aria-hidden="true"></i>';
        toast.appendChild(closeEl);
    } else {
        setTimeout(() => {
            toast.style.animation = "slideIn 0.3s ease reverse forwards";
            setTimeout(() => toast.remove(), 300);
        }, TOAST_DURATIONS[type] || TOAST_DURATIONS.success);
    }

    toast.addEventListener("click", () => {
        // Kapatma düğmesi silinince klavye odağı sayfanın başına düşmesin
        const hadFocus = toast.contains(document.activeElement);
        toast.remove();
        if (hadFocus && previousFocus && previousFocus.isConnected) previousFocus.focus();
    });
}

// --- OTURUM YÖNETİMİ ---
function getLoggedInUser() {
    const userStr = localStorage.getItem("user");
    return userStr ? JSON.parse(userStr) : null;
}

// Menüdeki "Bildirimler" ve "Hesabım" bağlantıları; yöneticinin kişisel bildirimi ve profili yoktur
function updateMemberLinks(user) {
    const account = document.getElementById("account-nav-item");
    if (account) account.style.display = user && user.role !== "admin" ? "block" : "none";
    // Bildirim sayfası açılınca hepsi okunmuş sayılır
    updateNavCount("notifications", user, window.location.pathname === "/bildirimler" ? 0 : user?.unread_notifications);
    updateNavCount("messages", user, user?.unread_messages);
}

function updateNavCount(name, user, value) {
    const item = document.getElementById(`${name}-nav-item`);
    const count = document.getElementById(`${name}-count`);
    if (!item || !count) return;
    item.style.display = user && user.role !== "admin" ? "block" : "none";
    const unread = Number(value) || 0;
    count.hidden = unread === 0;
    count.innerHTML = unread ? `${unread}<span class="sr-only"> yeni</span>` : "";
}

document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("time[data-local-time]").forEach(element => {
        element.textContent = new Date(element.dateTime).toLocaleString("tr-TR", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
    });
});

function updateAuthUI() {
    const user = getLoggedInUser();
    const authNavItem = document.getElementById("auth-nav-item");
    updateMemberLinks(user);
    const userNavItem = document.getElementById("user-nav-item");
    const adminNavItem = document.getElementById("admin-nav-item");

    if (user) {
        if (authNavItem) authNavItem.style.display = "none";
        if (adminNavItem) adminNavItem.style.display = user.role === 'admin' ? "block" : "none";
        if (userNavItem) {
            userNavItem.style.display = "flex";
            const usernameEl = document.getElementById("nav-username");
            const roleEl = document.getElementById("nav-role-badge");
            const userInfoContainer = userNavItem.querySelector(".user-info");

            if (usernameEl) usernameEl.textContent = user.name;
            if (roleEl) {
                if (user.role === "admin") {
                    roleEl.textContent = "Yönetici";
                } else {
                    roleEl.textContent = user.role === "disabled" ? "İhtiyaç sahibi" : "Bağışçı";
                }
                roleEl.className = `badge badge-${user.role}`;

                const oldVerified = userInfoContainer.querySelector(".badge-verified");
                if (oldVerified) oldVerified.remove();

                const oldPoints = userInfoContainer.querySelector(".badge-points");
                if (oldPoints) oldPoints.remove();

                if (user.is_verified && user.role !== "admin") {
                    const verifiedBadge = document.createElement("span");
                    verifiedBadge.className = "badge-verified";
                    verifiedBadge.textContent = user.role === "disabled" ? "Raporu onaylı" : "Onaylı";
                    userInfoContainer.appendChild(verifiedBadge);
                }

                const points = Number(user.goodness_points || 0);
                if (user.role === "donor" && points > 0) {
                    const pointsBadge = document.createElement("span");
                    pointsBadge.className = "badge-points";
                    pointsBadge.textContent = `${points} puan`;
                    userInfoContainer.appendChild(pointsBadge);
                }
            }
            const intro = document.getElementById("listings-intro");
            if (intro) {
                intro.textContent = {
                    disabled: "Size uygun bir bağışı talep edin veya neye ihtiyacınız olduğunu yazın.",
                    donor: "Bir ihtiyacı üstlenin veya elinizdeki eşyayı bağışlayın.",
                    admin: "Yönetici olarak görüntülüyorsunuz."
                }[user.role] || "";
            }
        }
    } else {
        if (authNavItem) authNavItem.style.display = "block";
        if (adminNavItem) adminNavItem.style.display = "none";
        if (userNavItem) userNavItem.style.display = "none";
    }
}

async function logout() {
    try {
        const res = await fetch("/api/auth/logout", {
            method: "POST",
            headers: { "X-CSRF-Token": getCsrfToken() }
        });
        const data = await res.json();
        if (data.csrf_token) setCsrfToken(data.csrf_token);
    } catch (err) {
        // Çıkışta yerel durumu yine temizle
    }
    localStorage.removeItem("user");
    showToast("Başarıyla çıkış yapıldı.");
    updateAuthUI();
    setTimeout(() => {
        window.location.href = "/";
    }, 800);
}

// --- HESABIM SAYFASI ---
function setupAccountForm(id, method, url, readBody, onSuccess) {
    const form = document.getElementById(id);
    if (!form) return;
    const error = form.querySelector(".form-error");
    const button = form.querySelector("button[type=submit]");
    form.addEventListener("submit", async event => {
        event.preventDefault();
        error.hidden = true;
        button.disabled = true;
        try {
            const response = await fetch(url, {
                method,
                headers: { "Content-Type": "application/json", "X-CSRF-Token": getCsrfToken() },
                body: JSON.stringify(readBody())
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || "İşlem tamamlanamadı.");
            onSuccess(data);
        } catch (err) {
            error.textContent = err instanceof TypeError || err instanceof SyntaxError
                ? "Sunucuya ulaşılamadı. Bağlantınızı kontrol edip yeniden deneyin."
                : err.message;
            error.hidden = false;
        }
        button.disabled = false;
    });
}

document.addEventListener("DOMContentLoaded", () => {
    const value = id => document.getElementById(id)?.value;
    const saved = data => {
        localStorage.setItem("user", JSON.stringify(data.user));
        updateAuthUI();
        showToast(data.message);
    };
    setupAccountForm("form-account-info", "PUT", "/api/auth/profile",
        () => ({ name: value("account-name"), address: value("account-address") }), saved);
    setupAccountForm("form-account-phone", "PUT", "/api/auth/profile",
        () => ({ phone: value("account-phone"), current_password: value("account-phone-password") }),
        data => {
            saved(data);
            document.getElementById("account-phone").value = data.user.phone || "";
            const password = document.getElementById("account-phone-password");
            if (password) password.value = "";
            const hint = document.getElementById("account-phone-hint");
            if (!data.user.phone_verified) hint.textContent = "Numaranız kaydedildi ama doğrulanmadı, bu yüzden SMS gönderilmez.";
        });
    setupAccountForm("form-account-delete", "DELETE", "/api/auth/account",
        () => ({ confirm: document.getElementById("account-delete-confirm").checked, current_password: value("account-delete-password") }),
        () => {
            localStorage.removeItem("user");
            window.location.href = "/?hesap=silindi";
        });
});

// --- AUTH (GİRİŞ/KAYIT) SAYFASI İŞLEMLERİ ---
function finishLogin(data) {
    if (data.csrf_token) setCsrfToken(data.csrf_token);
    localStorage.setItem("user", JSON.stringify(data.user));
    showToast("Giriş yapıldı.");
    updateAuthUI();
    setTimeout(() => {
        window.location.href = data.user.role === "admin" ? "/admin" : "/listings-view";
    }, 1000);
}

// Yönetici girişinde ikinci adım; ilk girişte karekodla kurulum da burada yapılır
async function openTwoFactorStep(mode) {
    if (mode === "setup") {
        const response = await fetch("/api/auth/2fa/setup", {
            method: "POST",
            headers: { "X-CSRF-Token": getCsrfToken() }
        });
        const data = await response.json();
        if (!response.ok) {
            showToast(data.error || "Doğrulama kurulumu açılamadı.", "danger");
            return;
        }
        document.getElementById("twofa-qr").src = data.qr;
        document.getElementById("twofa-secret").textContent = data.secret.match(/.{1,4}/g).join(" ");
    }
    document.getElementById("twofa-setup").style.display = mode === "setup" ? "grid" : "none";
    document.getElementById("auth-tabs").style.display = "none";
    document.getElementById("form-login").style.display = "none";
    document.getElementById("form-2fa").style.display = "block";
    document.getElementById("twofa-code").focus();
}

function setupTwoFactorForm() {
    const form = document.getElementById("form-2fa");
    if (!form) return;
    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const codeInput = document.getElementById("twofa-code");
        try {
            const response = await fetch("/api/auth/2fa/verify", {
                method: "POST",
                headers: { "Content-Type": "application/json", "X-CSRF-Token": getCsrfToken() },
                body: JSON.stringify({ code: codeInput.value })
            });
            const data = await response.json();
            if (response.ok) {
                finishLogin(data);
                return;
            }
            showToast(data.error || "Kod doğrulanamadı.", "danger");
            codeInput.value = "";
            codeInput.focus();
        } catch (err) {
            showToast("Sunucu ile bağlantı kurulamadı.", "danger");
        }
    });
    document.getElementById("twofa-back").addEventListener("click", () => window.location.reload());
}

// Hızlı Giriş'ten dönüldü ve sunucu oturumu açtı; sayfaların beklediği kullanıcı bilgisi alınıp devam edilir
async function completeFastLogin() {
    const user = await syncServerSession();
    if (!user) return;
    updateAuthUI();
    setTimeout(() => { window.location.replace("/listings-view"); }, 1000);
}

function setupAuthForms() {
    const loginTab = document.getElementById("tab-login");
    const registerTab = document.getElementById("tab-register");
    const loginForm = document.getElementById("form-login");
    const registerForm = document.getElementById("form-register");
    const registerRoles = document.querySelectorAll('input[name="register-role"]');
    const consentBox = document.getElementById("register-consent-box");
    const consentInput = document.getElementById("register-consent");

    if (loginTab && registerTab) {
        loginTab.addEventListener("click", () => {
            loginTab.classList.add("active");
            registerTab.classList.remove("active");
            loginTab.setAttribute("aria-pressed", "true");
            registerTab.setAttribute("aria-pressed", "false");
            loginForm.style.display = "block";
            registerForm.style.display = "none";
        });

        registerTab.addEventListener("click", () => {
            registerTab.classList.add("active");
            loginTab.classList.remove("active");
            registerTab.setAttribute("aria-pressed", "true");
            loginTab.setAttribute("aria-pressed", "false");
            registerForm.style.display = "block";
            loginForm.style.display = "none";
        });
    }

    if (registerRoles.length && consentBox) {
        // Engellilik bilgisi özel nitelikli veridir; açık rıza yalnızca bu rol seçildiğinde istenir
        const onRoleChange = (e) => {
            const needsConsent = e.target.value === "disabled";
            consentBox.style.display = needsConsent ? "block" : "none";
            consentInput.required = needsConsent;
            if (!needsConsent) consentInput.checked = false;
            // Eşya yalnızca ihtiyaç sahibine gider; bağışçıdan adres istenmez
            document.getElementById("register-address-field").style.display = needsConsent ? "" : "none";
            document.getElementById("register-address").required = needsConsent;
        };
        registerRoles.forEach(input => input.addEventListener("change", onRoleChange));

        // Ana sayfadaki "Bir ihtiyacım var" / "Bağış yapmak istiyorum" düğmeleri rolü seçili getirir
        const requested = [...registerRoles].find(
            input => input.value === new URLSearchParams(window.location.search).get("rol")
        );
        if (requested && registerTab) {
            registerTab.click();
            requested.click();
        }
    }

    if (registerForm?.dataset.verifiedPhone && registerTab) registerTab.click();
    if (document.getElementById("fast-login-done")) completeFastLogin();

    if (loginForm) {
        loginForm.addEventListener("submit", async (e) => {
            e.preventDefault();
            const identifier = document.getElementById("login-identifier").value;
            const password = document.getElementById("login-password").value;

            try {
                const response = await fetch("/api/auth/login", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRF-Token": getCsrfToken()
                    },
                    body: JSON.stringify({ identifier, password })
                });

                const data = await response.json();

                if (response.ok) {
                    if (data.csrf_token) setCsrfToken(data.csrf_token);
                    if (data.two_factor) {
                        document.getElementById("login-password").value = "";
                        await openTwoFactorStep(data.two_factor);
                        return;
                    }
                    finishLogin(data);
                } else {
                    showToast(data.error || "Giriş başarısız.", "danger");
                }
            } catch (err) {
                showToast("Sunucu ile bağlantı kurulamadı.", "danger");
            }
        });
    }

    if (registerForm) {
        registerForm.addEventListener("submit", async (e) => {
            e.preventDefault();
            const name = document.getElementById("register-name").value;
            const email = document.getElementById("register-email").value.trim();
            const phone = document.getElementById("register-phone").value.trim();
            const address = document.getElementById("register-address").value.trim();
            const password = document.getElementById("register-password")?.value;
            const role = document.querySelector('input[name="register-role"]:checked')?.value || "";

            const payload = {
                name, email, phone, role, password, auto_login: true,
                notice_read: document.getElementById("register-notice").checked,
                health_consent: consentInput.checked
            };
            if (role === "disabled") payload.address = address;
            // Numara Hızlı Giriş ile doğrulandıysa sunucu onu oturumdan alır, parola istenmez
            if (registerForm.dataset.verifiedPhone) payload.fast_login = true;

            try {
                const response = await fetch("/api/auth/register", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRF-Token": getCsrfToken()
                    },
                    body: JSON.stringify(payload)
                });

                const data = await response.json();

                if (response.ok) {
                    if (data.csrf_token) setCsrfToken(data.csrf_token);
                    localStorage.setItem("user", JSON.stringify(data.user));
                    showToast("Hesabınız açıldı.");
                    updateAuthUI();
                    setTimeout(() => {
                        window.location.href = "/listings-view";
                    }, 1000);
                } else {
                    showToast(data.error || "Kayıt başarısız.", "danger");
                }
            } catch (err) {
                showToast("Sunucu ile bağlantı kurulamadı.", "danger");
            }
        });
    }
}

// --- İLAN (LISTING) SAYFASI İŞLEMLERİ ---
let allListings = [];

async function loadListings(silent = false) {
    const grid = document.getElementById("listings-grid");
    if (!grid) return;

    if (!silent) {
        grid.innerHTML = '<div class="empty"><p>İlanlar yükleniyor.</p></div>';
    }

    try {
        const response = await fetch("/api/listings");
        const freshListings = await response.json();

        if (silent && JSON.stringify(allListings) === JSON.stringify(freshListings)) {
            return;
        }

        if (silent) {
            announceShipmentChanges(allListings, freshListings);
            syncServerSession().then(updateAuthUI); // Değişiklikle birlikte yeni bildirim gelmiş olabilir
        }
        allListings = freshListings;
        populateCityFilter();
        if (typeof applyFilters === "function") {
            applyFilters();
        } else {
            displayListings(allListings);
        }
        if (!silent) focusLinkedListing();
        loadSuggestion();
    } catch (err) {
        if (!silent) {
            grid.innerHTML = '<div class="empty"><p>İlanlar yüklenemedi.</p><button type="button" class="btn" onclick="loadListings()">Tekrar dene</button></div>';
        }
    }
}

// --- OTOMATİK ÖNERİ: "Size uygun bir ... bulundu. İster misiniz?" ---
let currentSuggestion = null;

async function loadSuggestion() {
    const box = document.getElementById("suggestion-box");
    const user = getLoggedInUser();
    if (!box) return;

    let next = null;
    if (user && user.role === "disabled" && user.is_verified) {
        try {
            const response = await fetch("/api/listings/suggestions");
            if (!response.ok) return;
            next = (await response.json())[0] || null;
        } catch (err) {
            return; // Bağlantı koptuysa ekrandaki soru yerinde kalır
        }
    }
    // Aynı soru yeniden çizilmez; ekran okuyucu tekrar okumaz ve klavye odağı kaybolmaz
    if (JSON.stringify(next) === JSON.stringify(currentSuggestion)) return;
    currentSuggestion = next;
    box.innerHTML = next ? suggestionMarkup(next) : "";
    box.style.display = next ? "grid" : "none";
}

function suggestionMarkup(s) {
    const d = s.donation;
    const list = (items, icon, className) => items.length
        ? `<ul class="${className}">${items.map(item => `<li><i class="fa-solid ${icon}" aria-hidden="true"></i> ${escapeHtml(item)}</li>`).join("")}</ul>`
        : "";
    const photo = d.image_url
        ? `<img class="listing-photo" alt="Bağışın fotoğrafı: ${escapeHtml(d.title)}" src="${escapeHtml(d.image_url.startsWith("http") ? d.image_url : `/static/${d.image_url}`)}">`
        : "";
    return `
        ${photo}
        <div>
            <h2 id="suggestion-title">Size uygun olabilecek bir ${escapeHtml(s.device)} bulundu</h2>
            <p><strong>${escapeHtml(d.title)}</strong></p>
            <p>${escapeHtml(d.description)}</p>
            ${list(s.reasons, "fa-check", "suggestion-reasons")}
            ${list(s.warnings, "fa-circle-info", "suggestion-warnings")}
            <p>Kargoyla adresinize gelir${s.delivery_address ? `: <strong>${escapeHtml(s.delivery_address)}</strong>` : ""}. Kargo ücretini bağışçı öder; adınızı, telefonunuzu ve adresinizi görmez.</p>
            ${s.held_until ? `<p>Bu bağışı <strong>${escapeHtml(suggestionDeadline(s))}</strong> saatine kadar sizin için ayırdık.</p>` : ""}
            <p class="suggestion-question">İster misiniz?</p>
            <div class="suggestion-actions">
                <button type="button" class="btn btn--donate btn--lg" onclick="answerSuggestion(true)">Evet, istiyorum</button>
                <button type="button" class="btn btn--lg" onclick="answerSuggestion(false)">Hayır</button>
                <button type="button" class="btn btn--lg" onclick="speakSuggestion()"><i class="fa-solid fa-volume-high" aria-hidden="true"></i> Dinle</button>
            </div>
        </div>`;
}

function suggestionDeadline(s) {
    return new Date(s.held_until).toLocaleString("tr-TR", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
}

function speakSuggestion() {
    if (!currentSuggestion) return;
    const s = currentSuggestion;
    const sentences = [`Size uygun olabilecek bir ${s.device} bulundu`, s.donation.title, s.donation.description,
        ...s.reasons, ...s.warnings, "Kargoyla adresinize gelir",
        ...(s.held_until ? [`Bu bağışı ${suggestionDeadline(s)} saatine kadar sizin için ayırdık`] : []), "İster misiniz?"];
    speakTurkish(sentences.map(text => text.trim().replace(/[.!?]*$/, m => m || ".")).join(" "));
}

async function answerSuggestion(accept) {
    if (!currentSuggestion) return;
    const box = document.getElementById("suggestion-box");
    const buttons = box.querySelectorAll("button");
    buttons.forEach(b => { b.disabled = true; });
    try {
        const response = await fetch(`/api/listings/${currentSuggestion.need_id}/suggestion`, {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-CSRF-Token": getCsrfToken() },
            body: JSON.stringify({ donation_id: currentSuggestion.donation.id, accept })
        });
        const data = await response.json();
        showToast(data.message || data.error || "Cevabınız kaydedilemedi.", response.ok ? "success" : "danger");
        await loadListings();
    } catch (err) {
        showToast("Sunucu ile bağlantı hatası.", "danger");
    } finally {
        buttons.forEach(b => { b.disabled = false; });
    }
}

const LISTING_STATUS_TAGS = {
    rejected: ["tag--bad", "Reddedildi"],
    insufficient_document: ["tag--wait", "Belge yetersiz"],
    pending_verification: ["tag--wait", "Yönetici onayı bekliyor"]
};

function listingTypeTag(l) {
    return l.listing_type === "need"
        ? '<span class="tag tag--need">İhtiyaç</span>'
        : '<span class="tag tag--donation">Bağış</span>';
}

function listingPlace(l) {
    return [l.district, l.city].filter(Boolean).join(", ");
}

function cargoCodeMarkup(l, note) {
    return `
        <div class="cargo">
            <strong>${escapeHtml(l.cargo_company)}</strong>
            <code>${escapeHtml(l.cargo_code)}</code>
            ${note}
        </div>`;
}

// Eşyayı alacak engelli bireyin gördüğü teslimat bilgisi
function recipientDeliveryMarkup(l, button) {
    const id = Number(l.id);
    const isNeed = l.listing_type === "need";
    const senderName = escapeHtml((isNeed ? l.matched_donor_name : l.creator_name) || "Bağışçı");
    const received = button(`closeListing(${id})`, "Teslim aldım", "btn--donate");
    // Paket yola çıkmadan: ihtiyaç sahibi gönderiyi istemeyebilir, bağışı isteyen talebini geri çekebilir
    const refuse = isNeed
        ? button(`declineMatch(${id}, ${Number(l.matched_donor_id)})`, "Bu bana uygun değil", "btn--danger btn--sm")
        : button(`cancelMatch(${id})`, "Talebimi geri çek", "btn--danger btn--sm");

    if (l.shipment) {
        const item = l.shipment.item ? `<strong>${escapeHtml(l.shipment.item)}</strong>` : "";
        const isShop = l.shipment.source === "shop";
        return {
            created: isShop
                ? `<p>${senderName} ihtiyacınızı üstlendi, yenisini alıyor.</p>${refuse}`
                : `<p>${senderName} elindekini size gönderecek.${item ? ` Yazdığı özellikler: ${item}.` : ""}</p>${refuse}`,
            paid: `<p>${senderName} sizin için ${item} aldı. Firma paketi hazırlıyor.</p>`,
            in_transit: `<p><strong>Paketiniz yolda.</strong>${shipmentTime("Kargoya verildi", l.shipment.picked_up_at)}</p>${received}`,
            arrived: `<p><strong>Kargo, paketi teslim ettiğini bildirdi.</strong> Aldınız mı?${shipmentTime("Teslim", l.shipment.arrived_at)}</p>${received}`
        }[l.shipment.status] || "";
    }
    // Kargo kodu çıkmadan "Teslim aldım" denirse adres silinir ve paket gönderilemez
    return l.cargo_code
        ? `${cargoCodeMarkup(l, "Bağışçı paketi bu kodla gönderecek.")}${received}`
        : `<p>${senderName} eşyayı size gönderecek. Kargo kodu hazırlanıyor, adresinizi görmüyor.</p>${refuse}`;
}

function shipmentTime(label, value) {
    if (!value) return "";
    const time = new Date(value).toLocaleString("tr-TR", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
    return `<br><span class="muted">${label}: ${escapeHtml(time)}</span>`;
}

// Kargodan gelen yeni durumu, kart yenilenirken ekran okuyucunun da duyacağı biçimde bildirir
function announceShipmentChanges(before, after) {
    const user = getLoggedInUser();
    if (!user || user.role === "admin") return;
    const previous = new Map(before.map(l => [l.id, l.shipment?.status]));
    after.forEach(l => {
        const status = l.shipment?.status;
        if (!previous.get(l.id) || previous.get(l.id) === status) return;
        const isRecipient = user.id === (l.listing_type === "need" ? l.created_by : l.matched_donor_id);
        const message = {
            in_transit: isRecipient ? "Paketiniz yola çıktı." : "Gönderdiğiniz paket yola çıktı.",
            arrived: isRecipient ? "Paketiniz teslim edildi. Aldıysanız onaylayın." : "Gönderdiğiniz paket teslim edildi."
        }[status];
        if (message) showToast(`${l.title}: ${message}`);
    });
}

// Gönderenin (bağışçının) gördüğü paket aşamaları; alıcının bilgileri hiç gelmez
function shipmentStepsMarkup(l) {
    const s = l.shipment;
    const isShop = s.source === "shop";
    const steps = isShop
        ? ["Ödeme yapıldı", "Ürün hazırlanıp kargoya veriliyor", "Paket yolda", "Alıcı teslim aldığını onaylar"]
        : [l.listing_type === "need" ? "İhtiyacı üstlendiniz" : "Bağışınız talep edildi",
            "Paketi bu kodla kargoya verin", "Paket yolda", "Alıcı teslim aldığını onaylar"];
    const current = { created: isShop ? 0 : 1, paid: 1, in_transit: 2, arrived: 3 }[s.status] ?? steps.length;
    return `
        ${isShop && s.item ? `<p><strong>${escapeHtml(s.item)}</strong>, ${escapeHtml(s.price)}</p>` : ""}
        ${donorStepsMarkup(steps, current)}
        ${s.status === "in_transit" ? `<p>Yolda${shipmentTime("Kargoya verildi", s.picked_up_at)}</p>` : ""}
        <p><i class="fa-solid fa-lock" aria-hidden="true"></i> Teslimat adresi gizli</p>`;
}

// Bağışçının nerede olduğunu ve sırada ne yapacağını gösteren kısa liste
function donorStepsMarkup(steps, current) {
    return `<ol class="next-steps">${steps.map((step, index) => {
        const done = index < current;
        const state = done ? "is-done" : (index === current ? "is-current" : "");
        return `<li class="${state}"${index === current ? ' aria-current="step"' : ""}>${escapeHtml(step)}${done ? '<span class="sr-only"> (tamam)</span>' : ""}</li>`;
    }).join("")}</ol>`;
}

// Eşyayı gönderecek bağışçının gördüğü teslimat bilgisi; alıcının bilgileri hiç gelmez
function senderDeliveryMarkup(l, button) {
    const id = Number(l.id);
    const isNeed = l.listing_type === "need";
    const first = isNeed ? "İhtiyacı üstlendiniz" : "Bağışınız talep edildi";
    const giveUp = isNeed ? button(`cancelMatch(${id})`, "Vazgeç", "btn--danger btn--sm") : "";
    if (l.shipment) {
        const code = encodeURIComponent(l.shipment.code);
        if (l.shipment.status !== "created") return shipmentStepsMarkup(l);
        if (l.shipment.source === "shop") {
            return `<p>Siparişiniz ödeme bekliyor.</p><a href="/deneme-magaza/${code}" class="btn btn--need">Ödemeyi tamamla</a>${giveUp}`;
        }
        return `
            ${shipmentStepsMarkup(l)}
            <div class="cargo">
                <strong>Kargo kodunuz</strong>
                <code>${escapeHtml(l.shipment.code)}</code>
                Üzerine adres yazmayın. Kargo ücretini siz ödersiniz.
            </div>
            <a href="/paket-etiketi/${code}" class="btn btn--donate">Paket etiketini aç</a>${giveUp}`;
    }
    const parts = [];
    if (l.cargo_code) {
        parts.push(donorStepsMarkup([first, "Kargo kodunuz hazır", "Eşyayı paketleyip bu kodla şubeye bırakın", "Alıcı teslim aldığını onaylar"], 2));
        parts.push(cargoCodeMarkup(l, "Paketi şubeye bırakırken bu kodu söyleyin. Alıcı adresi gerekmez. Kargo ücretini siz ödersiniz."));
    } else {
        parts.push(donorStepsMarkup([first, "Kargo kodunuz hazırlanıyor, burada görünecek", "Eşyayı paketleyip bu kodla şubeye bırakın", "Alıcı teslim aldığını onaylar"], 1));
        parts.push("<p>Şimdilik eşyayı paketleyip hazır tutabilirsiniz.</p>");
    }
    if (isNeed && !l.cargo_code) {
        const query = encodeURIComponent(l.title);
        parts.push(`<a href="https://www.google.com/search?tbm=shop&q=${query}" target="_blank" rel="noopener noreferrer" class="btn btn--sm">Mağazalarda ara</a>`);
    }
    return parts.join("") + giveUp;
}

// --- "ELİMDE VAR" VE "ÜSTLEN" ---
function openOwnModal(listingId) {
    const listing = allListings.find(l => l.id === listingId);
    if (!listing) return;
    document.getElementById("form-own").reset();
    document.getElementById("own-listing-id").value = listingId;
    document.getElementById("own-need-title").textContent = listing.title;
    document.getElementById("own-error").hidden = true;
    renderDeviceQuestions(document.getElementById("own-specs"), listing.device, "offer", "own", listing.own_questions || []);
    document.getElementById("own-modal").style.display = "flex";
}

function closeOwnModal() {
    document.getElementById("own-modal").style.display = "none";
}

async function claimNeed(listingId, payload) {
    const response = await fetch(`/api/listings/${listingId}/match`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": getCsrfToken() },
        body: JSON.stringify(payload)
    });
    return { ok: response.ok, data: await response.json() };
}

async function buyForNeed(listingId) {
    try {
        const { ok, data } = await claimNeed(listingId, { method: "buy" });
        if (ok && data.shop_url) {
            window.location.href = data.shop_url;
            return;
        }
        showToast(data.error || "İşlem tamamlanamadı.", "danger");
        loadListings();
    } catch (err) {
        showToast("Sunucu ile bağlantı hatası.", "danger");
    }
}

document.addEventListener("DOMContentLoaded", () => {
    const form = document.getElementById("form-own");
    if (!form) return;
    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const errorBox = document.getElementById("own-error");
        errorBox.hidden = true;
        try {
            const listingId = Number(document.getElementById("own-listing-id").value);
            const { ok, data } = await claimNeed(listingId,
                { method: "own", specs: readDeviceAnswers(document.getElementById("own-specs")) });
            if (ok) {
                closeOwnModal();
                showToast(data.message);
                await loadListings();
                showOwnListing(listingId);
            } else {
                errorBox.textContent = data.error || "İşlem tamamlanamadı.";
                errorBox.hidden = false;
                errorBox.scrollIntoView({ block: "center" });
            }
        } catch (err) {
            showToast("Sunucu ile bağlantı hatası.", "danger");
        }
    });
});

// --- CİHAZ SORULARI: cihaz seçilince iki tarafa da aynı kısa sorular sorulur ---
function deviceSchema() {
    const source = document.getElementById("device-schema");
    return source ? JSON.parse(source.textContent) : {};
}

// `only` verilirse yalnızca bu sorular gösterilir; ölçüler dışında hepsi zorunludur.
// Kilo ve genişlik ihtiyaç sahibine sorulmaz.
function renderDeviceQuestions(box, deviceKey, side, prefix, only = null) {
    const fields = (deviceSchema()[deviceKey]?.fields || [])
        .filter(f => (!only || only.includes(f.key)) && !(side === "need" && f.donor_only));
    box.innerHTML = fields.map(f => {
        const id = `${prefix}-spec-${f.key}`;
        const isRequired = only && !f.donor_only;
        const required = isRequired ? "required" : "";
        const describedBy = f.hint ? `aria-describedby="${id}-hint"` : "";
        const control = f.options.length
            ? `<select id="${id}" data-spec="${f.key}" ${required} ${describedBy}>
                <option value="">${only ? "Seçin" : (side === "need" ? "Fark etmez veya bilmiyorum" : "Bilmiyorum")}</option>
                ${f.options.map(([value, label]) => `<option value="${escapeHtml(value)}">${escapeHtml(label)}</option>`).join("")}</select>`
            : `<input type="number" id="${id}" data-spec="${f.key}" min="${f.min}" max="${f.max}" step="1" inputmode="numeric" placeholder="${isRequired ? "" : "Bilmiyorsanız boş bırakın"}" ${required} ${describedBy}>`;
        return `<div class="field"><label for="${id}">${escapeHtml(f[side])}</label>${control}
            ${f.hint ? `<span id="${id}-hint" class="hint">${escapeHtml(f.hint)}</span>` : ""}</div>`;
    }).join("");
}

function readDeviceAnswers(box) {
    return Object.fromEntries([...box.querySelectorAll("[data-spec]")].map(el => [el.dataset.spec, el.value.trim()]));
}

function setupDeviceQuestions(prefix, side) {
    const select = document.getElementById(`${prefix}-device`);
    const title = document.getElementById(`${prefix}-title`);
    if (!select || !title) return;
    let suggested = "";
    select.addEventListener("change", () => {
        renderDeviceQuestions(document.getElementById(`${prefix}-specs`), select.value, side, prefix);
        // Başlık boşsa veya hâlâ bizim önerimizse cihazın adıyla doldurulur
        if (!title.value.trim() || title.value === suggested) {
            suggested = select.value === "other" ? "" : select.selectedOptions[0].textContent;
            title.value = suggested;
        }
    });
}

function appendDevice(formData, prefix) {
    formData.append("device", document.getElementById(`${prefix}-device`).value);
    formData.append("specs", JSON.stringify(readDeviceAnswers(document.getElementById(`${prefix}-specs`))));
}

// İlanın durumuna ve bakan kişiye göre sağ sütunda gösterilecek bilgi ve düğmeler
function listingActionsMarkup(l, user) {
    const id = Number(l.id);
    const isNeed = l.listing_type === "need";
    const isOwner = Boolean(user) && user.id === l.created_by;
    const isPartner = Boolean(user) && user.id === l.matched_donor_id;
    const partnerName = escapeHtml(l.matched_donor_name || "bir üye");
    // Düğmeler arasında gezen ekran okuyucu kullanıcısı hangi ilanda olduğunu duysun
    const button = (action, label, variant = "") =>
        `<button type="button" onclick="${action}" class="btn ${variant}" aria-label="${label}: ${escapeHtml(l.title)}">${label}</button>`;

    if (l.status === "closed") {
        return l.shipment && l.shipment.code
            ? `<p><strong>Yardımınız ulaştı.</strong></p>${shipmentStepsMarkup(l)}`
            : "<p>Teslim edildi, ilan tamamlandı.</p>";
    }

    if (l.status !== "open") {
        // İhtiyaç ilanında alıcı ilanın sahibi, bağış ilanında talep eden kişidir
        const isRecipient = isNeed ? isOwner : isPartner;
        const isSender = isNeed ? isPartner : isOwner;
        if (isRecipient) return recipientDeliveryMarkup(l, button);
        if (isSender) return senderDeliveryMarkup(l, button);
        return "<p>Eşleşti, teslimat bekleniyor.</p>";
    }

    if (isOwner && l.fulfilled_by_id) {
        return "<p>Bu ihtiyacınız için bir bağış ayrıldı. Vazgeçerseniz ilanınız yeniden yayınlanır.</p>";
    }

    if (isOwner) {
        const waiting = isNeed && l.approval_status !== "approved"
            ? "Raporunuz onaylanınca ilanınız yayınlanır."
            : (isNeed ? "İlanınız yayında. Bir bağışçı bekleniyor." : (l.is_held ? "İlanınız yayında. Uygun birine soruldu, cevabı bekleniyor." : "İlanınız yayında. Bir talep bekleniyor."));
        const reason = l.rejection_reason ? `<p class="note note--warn">${escapeHtml(l.rejection_reason)}</p>` : "";
        return `${reason}<p>${waiting}</p>${button(`deleteListing(${id})`, "İlanı kaldır", "btn--danger btn--sm")}`;
    }

    if (!user) {
        return `<a href="/auth/view" class="btn">${isNeed ? "Destek olmak için giriş yapın" : "Talep etmek için giriş yapın"}</a>`;
    }
    if (!isNeed && l.is_held) {
        return "<p>Şu an daha uzun süredir bekleyen birine soruluyor. Cevap gelmezse sıra ilerler.</p>";
    }
    if (!isNeed && user.role === "disabled") {
        return user.is_verified
            ? button(`matchListing(${id})`, "Talep et", "btn--donate")
            : "<p>Talep edebilmek için önce raporunuzun onaylanması gerekiyor.</p>";
    }
    if (isNeed && user.role === "donor" && l.approval_status === "approved") {
        return button(`openOwnModal(${id})`, "Elimde var", "btn--donate")
            + "<p>Elinizdekini kargoyla gönderirsiniz.</p>"
            + (l.can_buy
                ? button(`buyForNeed(${id})`, "Üstlen", "btn--need") + "<p>Yenisini anlaşmalı firmadan alırsınız.</p>"
                : "");
    }
    if (!isNeed && user.role === "donor") {
        return "<p>Bu, başka bir bağışçının ilanı. Bunu yalnızca ihtiyaç sahipleri talep edebilir.</p>";
    }
    return `<p>${isNeed ? "Bir bağışçı bekleniyor." : "Bir talep bekleniyor."}</p>`;
}

// --- MESAJLAŞMA: yalnızca eşleşen iki kişi yazışır ---
function messageLinkMarkup(l, user) {
    const isParty = user && l.status === "matched" && [l.created_by, l.matched_donor_id].includes(user.id);
    if (!isParty) return "";
    const label = user.role === "donor" ? "İhtiyaç sahibine yaz" : "Bağışçıya yaz";
    return `<a href="/mesajlar/${Number(l.id)}" class="btn btn--sm" aria-label="${label}: ${escapeHtml(l.title)}"><i class="fa-regular fa-message" aria-hidden="true"></i> ${label}</a>`;
}

const MESSAGE_POLL_MS = 10000;

function setupConversation() {
    const root = document.getElementById("conversation");
    if (!root) return;
    const byId = (id) => document.getElementById(id);
    const url = `/api/messages/${Number(root.dataset.listingId)}`;
    const list = byId("message-list"), form = byId("form-message"), body = byId("message-body");
    const errorBox = byId("message-error"), status = byId("message-status"), toggle = byId("conversation-toggle");
    let lastId = 0;
    let lastLoad = Promise.resolve();
    let waitingLoads = 0;
    let actions = 0; // Kişinin işlemleri; işlemden önce başlamış yoklama eski durumu getirir, ekrana yazılmaz
    let voiceSession = null;

    function addMessage(message) {
        if (message.id <= lastId) return;
        lastId = message.id;
        const item = document.createElement("li");
        item.className = `message${message.mine ? " message--mine" : ""}`;
        const time = new Date(message.created_at).toLocaleString("tr-TR", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
        item.innerHTML = `<span class="muted">${message.mine ? "Siz" : escapeHtml(root.dataset.person)}, ${escapeHtml(time)}</span>${escapeHtml(message.body)}`;
        list.appendChild(item);
        list.scrollTop = list.scrollHeight;
        byId("message-empty").hidden = true;
    }

    function showState(data) {
        if (data.closed_text) errorBox.hidden = true; // Yeniden açılınca eski uyarı görünmesin
        byId("conversation-closed").hidden = !data.closed_text;
        // Aynı metin yeniden yazılırsa ekran okuyucu her yoklamada tekrar okur
        if (byId("conversation-closed").textContent !== (data.closed_text || "")) byId("conversation-closed").textContent = data.closed_text || "";
        form.hidden = Boolean(data.closed_text);
        byId("conversation-report").hidden = !data.can_report;
        toggle.hidden = Boolean(data.closed_text) && !data.can_reopen;
        toggle.dataset.close = data.closed_text ? "" : "1";
        toggle.textContent = data.closed_text ? "Konuşmayı yeniden aç" : "Konuşmayı kapat";
    }

    // Yoklamalar sırayla yapılır; işlemden sonra istenen yoklama süren yoklamayı bekler, atlanmaz
    function load() {
        waitingLoads += 1;
        lastLoad = lastLoad.then(refresh).finally(() => { waitingLoads -= 1; });
        return lastLoad;
    }

    async function refresh() {
        const startedAt = actions;
        try {
            const response = await fetch(`${url}?after=${lastId}`);
            if (response.status === 401 || response.status === 404) {
                // Oturum bitti veya eşleşme bozuldu
                showState({ closed_text: "Bu konuşma artık açık değil." });
                return;
            }
            const data = await response.json();
            if (!response.ok) throw new Error(data.error);
            data.messages.forEach(addMessage);
            byId("message-empty").hidden = lastId > 0;
            updateNavCount("messages", getLoggedInUser(), data.unread);
            if (startedAt === actions) showState(data);
        } catch (err) {
            status.textContent = "Bağlantı kurulamadı, yeniden denenecek.";
        }
    }

    async function post(path, payload) {
        errorBox.hidden = true;
        actions += 1;
        try {
            const response = await fetch(url + path, {
                method: "POST",
                headers: { "Content-Type": "application/json", "X-CSRF-Token": getCsrfToken() },
                body: JSON.stringify(payload)
            });
            const data = await response.json();
            if (response.ok) return data;
            throw new Error(data.error);
        } catch (err) {
            errorBox.textContent = err.message || "Bağlantı kurulamadı. Tekrar deneyin.";
            errorBox.hidden = false;
            return null;
        } finally {
            actions += 1;
        }
    }

    function stopVoice() {
        if (voiceSession) voiceSession.cancel();
        voiceSession = null;
        byId("message-voice").querySelector("span").textContent = "Sesle yaz";
    }

    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        stopVoice();
        status.textContent = "";
        const button = form.querySelector('[type="submit"]');
        button.disabled = true;
        const sent = await post("", { body: body.value });
        button.disabled = false;
        if (!sent) {
            await load();  // Denetim konuşmayı durdurmuş olabilir
            return (form.hidden ? byId("conversation-closed") : body).focus();
        }
        body.value = "";
        status.textContent = "Mesajınız gönderildi.";
        await load();
        body.focus();
    });
    form.querySelectorAll("[data-ready-text]").forEach(button => button.addEventListener("click", () => {
        body.value = button.textContent;
        body.focus();
    }));
    byId("message-voice").addEventListener("click", () => {
        if (voiceSession) return voiceSession.stop();
        const before = body.value.trim();
        const write = (text) => { body.value = `${before} ${text}`.trim().slice(0, body.maxLength); };
        voiceSession = createTurkishVoiceSession({
            onInterim: write,
            onComplete: (text) => {
                stopVoice();
                write(text);
                status.textContent = text ? "Yazıldı. Kontrol edip Gönder'e basın." : "Sizi duyamadım. Tekrar deneyin.";
                body.focus();
            },
            onError: () => {
                stopVoice();
                status.textContent = "Mikrofon açılamadı. Tarayıcının mikrofon iznini kontrol edin.";
            }
        });
        if (!voiceSession) {
            status.textContent = "Bu tarayıcı konuşmayı yazıya çeviremiyor.";
            return;
        }
        byId("message-voice").querySelector("span").textContent = "Dinlemeyi bitir";
        status.textContent = "Dinliyorum, acele etmeyin.";
        voiceSession.start();
    });
    toggle.addEventListener("click", async () => {
        const data = await post("/state", { closed: Boolean(toggle.dataset.close) });
        if (data) showState(data);
    });
    byId("form-message-report").addEventListener("submit", async (e) => {
        e.preventDefault();
        const data = await post("/report", { reason: byId("message-report-reason").value });
        if (!data) return;
        byId("conversation-report").open = false;
        showState(data);
        showToast("Şikâyetiniz yöneticiye iletildi.");
    });
    load();
    setInterval(() => { if (!document.hidden && !waitingLoads) load(); }, MESSAGE_POLL_MS);
}

document.addEventListener("DOMContentLoaded", setupConversation);

// --- İLAN ŞİKÂYETİ ---
function complaintMarkup(l, user) {
    if (!user || user.role === "admin" || user.id === l.created_by) return "";
    return l.complained
        ? '<p class="complained"><i class="fa-solid fa-flag" aria-hidden="true"></i> Şikâyet ettiniz.</p>'
        : `<button type="button" class="complain-btn" onclick="openComplaintModal(${Number(l.id)})" aria-label="Şikâyet et: ${escapeHtml(l.title)}"><i class="fa-regular fa-flag" aria-hidden="true"></i> Şikâyet et</button>`;
}

function openComplaintModal(listingId) {
    const listing = allListings.find(l => l.id === listingId);
    if (!listing) return;
    const form = document.getElementById("form-complaint");
    form.reset();
    form.dataset.listingId = listingId;
    document.getElementById("complaint-title").textContent = listing.title;
    document.getElementById("complaint-error").hidden = true;
    updateComplaintDetail();
    document.getElementById("complaint-modal").style.display = "flex";
}

function closeComplaintModal() {
    document.getElementById("complaint-modal").style.display = "none";
}

// "Başka bir neden" seçilince açıklama zorunlu olur
function updateComplaintDetail() {
    const isOther = document.querySelector("input[name=complaint-reason]:checked")?.value === "other";
    document.getElementById("complaint-detail").required = isOther;
    document.getElementById("complaint-detail-optional").hidden = isOther;
}

document.addEventListener("DOMContentLoaded", () => {
    const form = document.getElementById("form-complaint");
    if (!form) return;
    form.addEventListener("change", updateComplaintDetail);
    form.addEventListener("submit", async event => {
        event.preventDefault();
        const errorBox = document.getElementById("complaint-error");
        const button = form.querySelector("button[type=submit]");
        errorBox.hidden = true;
        button.disabled = true;
        try {
            const response = await fetch(`/api/listings/${form.dataset.listingId}/complaint`, {
                method: "POST",
                headers: { "Content-Type": "application/json", "X-CSRF-Token": getCsrfToken() },
                body: JSON.stringify({
                    reason: form.querySelector("input[name=complaint-reason]:checked")?.value,
                    detail: document.getElementById("complaint-detail").value
                })
            });
            const data = await response.json();
            if (response.ok) {
                closeComplaintModal();
                showToast(data.message);
                await loadListings();
            } else {
                errorBox.textContent = data.error || "Şikâyetiniz gönderilemedi.";
                errorBox.hidden = false;
            }
        } catch (err) {
            errorBox.textContent = "Sunucuya ulaşılamadı. Bağlantınızı kontrol edip yeniden deneyin.";
            errorBox.hidden = false;
        }
        button.disabled = false;
    });
});

// Fotoğrafı olmayan ilanda eşyanın türünü gösteren simge
const DEVICE_ICONS = {
    wheelchair: "fa-wheelchair", shower_chair: "fa-shower", walker: "fa-person-walking-with-cane", crutch: "fa-crutch",
    cane: "fa-person-walking-with-cane", white_cane: "fa-person-walking-with-cane", hospital_bed: "fa-bed",
    air_mattress: "fa-bed", blood_pressure: "fa-heart-pulse", ramp: "fa-wheelchair-move", braille: "fa-braille",
    voice_recorder: "fa-microphone", talking_watch: "fa-clock", hearing_battery: "fa-ear-listen"
};
const CATEGORY_ICONS = {
    "Medikal": "fa-kit-medical", "Erişilebilirlik": "fa-universal-access", "Eğitim": "fa-book-open", "Teknoloji": "fa-headphones"
};

function listingIcon(l) {
    return DEVICE_ICONS[l.device] || CATEGORY_ICONS[l.category] || "fa-box-open";
}

function listingMarkup(l, user, index) {
    const statusTag = l.listing_type === "need" && l.status === "open" ? LISTING_STATUS_TAGS[l.approval_status] : null;
    const photo = l.image_url
        ? `<img class="listing-photo" loading="${index < 4 ? "eager" : "lazy"}" alt="İlan fotoğrafı: ${escapeHtml(l.title)}" src="${escapeHtml(l.image_url.startsWith("http") ? l.image_url : `/static/${l.image_url}`)}">`
        : `<div class="listing-photo listing-photo--none listing-photo--${l.listing_type === "need" ? "need" : "donation"}"><i class="fa-solid ${listingIcon(l)}" aria-hidden="true"></i></div>`;
    const place = listingPlace(l);
    const report = l.creator_percentage && l.creator_group
        ? `Raporu onaylı (%${escapeHtml(l.creator_percentage)} ${escapeHtml(l.creator_group)})`
        : "Raporu onaylı";

    return `
        <article class="listing" id="listing-${Number(l.id)}" tabindex="-1">
            <div>
                <div class="listing-tags">
                    ${listingTypeTag(l)}
                    <span class="muted">${escapeHtml(l.category)}</span>
                    ${statusTag ? `<span class="tag ${statusTag[0]}">${statusTag[1]}</span>` : ""}
                </div>
                <h2>${escapeHtml(l.title)}</h2>
                <p class="listing-text">${l.description ? escapeHtml(l.description) : "Ayrıntılar giriş yapınca görünür."}</p>
                <div class="listing-meta">
                    ${place ? `<span>${escapeHtml(place)}</span>` : ""}
                    ${(l.specs || []).map(text => `<span>${escapeHtml(text)}</span>`).join("")}
                    ${l.max_weight_kg && !(l.specs || []).length ? `<span>En fazla ${Number(l.max_weight_kg)} kg taşır</span>` : ""}
                    ${l.creator_name ? `<span>${escapeHtml(l.creator_name)}</span>` : ""}
                    ${l.creator_is_verified && l.listing_type === "need" ? `<span class="verified"><i class="fa-solid fa-check" aria-hidden="true"></i> ${report}</span>` : ""}
                </div>
            </div>
            ${photo}
            <div class="listing-actions">${listingActionsMarkup(l, user)}${messageLinkMarkup(l, user)}${complaintMarkup(l, user)}</div>
        </article>`;
}

// Üstlenilebilecek ihtiyaç yokken bağışçıya nedenini ve ne yapabileceğini söyler
function donorNoteMarkup(user) {
    if (!user || user.role !== "donor" || !["all", "other-needs"].includes(currentMainFilter)) return "";
    if (allListings.some(l => l.listing_type === "need" && l.status === "open")) return "";
    return `
        <div class="empty">
            <p><strong>Şu an üstlenebileceğiniz bir ihtiyaç ilanı yok.</strong></p>
            <p>İhtiyaç ilanları, sahibinin raporu onaylanınca burada görünür. O zaman "Elimde var" veya "Üstlen" diyebilirsiniz.</p>
            <button type="button" class="btn btn--donate" onclick="document.getElementById('btn-new-listing').click()">Bağış ilanı aç</button>
        </div>`;
}

function displayListings(listings) {
    const grid = document.getElementById("listings-grid");
    if (!grid) return;

    const count = document.getElementById("listings-count");
    if (count) count.textContent = listings.length ? `${listings.length} ilan` : "";

    const user = getLoggedInUser();
    const donorNote = donorNoteMarkup(user);
    if (listings.length === 0 && donorNote) {
        grid.innerHTML = donorNote;
        return;
    }
    if (listings.length === 0) {
        grid.innerHTML = allListings.length === 0
            ? '<div class="empty"><p>Henüz ilan yok. İlk ilanı siz açabilirsiniz.</p></div>'
            : '<div class="empty"><p>Bu aramaya uyan ilan yok.</p><button type="button" class="btn" onclick="clearFilters()">Filtreleri temizle</button></div>';
        return;
    }

    // Karşılık verilebilecek ilanlar üstte, tamamlananlar en altta
    const statusRank = { open: 0, matched: 1, closed: 2 };
    // Kullanıcının kararını bekleyen teklifler her zaman en üstte
    // Kullanıcının kendi süren teslimatları her zaman en üstte
    const isMine = l => user && (l.created_by === user.id || l.matched_donor_id === user.id);
    // Sonra kişinin karşılık verebileceği tür: bağışçıya ihtiyaçlar, ihtiyaç sahibine bağışlar
    const wantedType = { donor: "need", disabled: "donation" }[user?.role];
    const rank = l => {
        if (l.status === "matched" && isMine(l)) return -2;
        if (l.status === "open" && l.listing_type === wantedType) return -1;
        return statusRank[l.status] ?? 1;
    };
    grid.innerHTML = donorNote + [...listings]
        .sort((a, b) => rank(a) - rank(b))
        .map((l, index) => listingMarkup(l, user, index))
        .join("");
}

// Ana sayfadaki "Şu an açık ilanlar" listesi
async function loadHomeListings() {
    const lists = { need: document.getElementById("home-needs"), donation: document.getElementById("home-donations") };
    const feature = document.getElementById("home-feature");
    if (!feature) return;

    const user = getLoggedInUser();
    const actions = document.getElementById("home-actions");
    if (user && actions) {
        const own = {
            disabled: '<a href="/listings-view?yeni=1" class="btn btn--need btn--lg"><i class="fa-solid fa-hand" aria-hidden="true"></i> İhtiyaç ilanı aç</a>',
            donor: '<a href="/listings-view?yeni=1" class="btn btn--donate btn--lg"><i class="fa-solid fa-gift" aria-hidden="true"></i> Bağış ilanı aç</a>',
            admin: '<a href="/admin" class="btn btn--donate btn--lg">Yönetim paneline git</a>'
        }[user.role] || "";
        actions.innerHTML = `${own}<a href="/listings-view" class="btn btn--lg">İlanlara göz at</a>`;
    }

    try {
        const response = await fetch("/api/listings");
        if (!response.ok) throw new Error();
        const open = (await response.json())
            .filter(l => l.status === "open" && (l.listing_type === "donation" || l.approval_status === "approved"))
            .reverse(); // En yeni ilan önce
        const photoUrl = l => l.image_url.startsWith("http") ? l.image_url : `/static/${l.image_url}`;
        const emptyText = { need: "Şu an açık ihtiyaç ilanı yok.", donation: "Şu an açık bağış ilanı yok." };
        // İlan listeleri yalnızca giriş yapanın sayfasında vardır
        for (const [type, list] of Object.entries(lists).filter(([, list]) => list)) {
            const items = open.filter(l => l.listing_type === type).slice(0, 4);
            list.innerHTML = items.length
                ? items.map(l => `
                    <li><a class="home-item" href="/listings-view#listing-${Number(l.id)}">
                        ${l.image_url
                            ? `<img loading="lazy" alt="" src="${escapeHtml(photoUrl(l))}">`
                            : `<span class="home-icon"><i class="fa-solid ${listingIcon(l)}" aria-hidden="true"></i></span>`}
                        <span><strong>${escapeHtml(l.title)}</strong><small>${escapeHtml(listingPlace(l) || l.category)}</small></span>
                    </a></li>`).join("")
                : `<li class="home-empty">${emptyText[type]}</li>`;
        }
        const newest = open.find(l => l.listing_type === "donation" && l.image_url);
        if (newest) {
            const place = listingPlace(newest);
            feature.innerHTML = `
                <img alt="${escapeHtml(newest.title)}" src="${escapeHtml(photoUrl(newest))}">
                <figcaption><strong>Yeni bağış:</strong> ${escapeHtml(newest.title)}${place ? `, ${escapeHtml(place)}` : ""}</figcaption>`;
            feature.hidden = false;
        }
    } catch (err) {
        Object.values(lists).filter(Boolean).forEach(list => {
            list.innerHTML = '<li class="home-empty">İlanlar yüklenemedi. Sayfayı yenileyip tekrar deneyin.</li>';
        });
    }
}

// Ana sayfadaki "Nasıl işliyor?": seçilen kişinin adımlarını gösterir
function showJourney(kind, animate) {
    document.querySelectorAll(".journey-btn").forEach(button => {
        const active = button.dataset.journey === kind;
        const panel = document.getElementById(`journey-${button.dataset.journey}`);
        button.setAttribute("aria-pressed", String(active));
        panel.hidden = !active;
        panel.classList.toggle("is-entering", active && animate);
    });
}

document.addEventListener("DOMContentLoaded", () => {
    const buttons = document.querySelectorAll(".journey-btn");
    if (!buttons.length) return;
    buttons.forEach(button => button.addEventListener("click", () => showJourney(button.dataset.journey, true)));
    if (getLoggedInUser()?.role === "donor") showJourney("donor", false);
});

let currentMainFilter = "all";

function setMainFilter(filterType) {
    currentMainFilter = filterType;
    applyFilters();
}

function clearFilters() {
    ["search-input", "filter-category", "filter-city"].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.value = "";
    });
    setMainFilter("all");
}

function populateCityFilter() {
    const select = document.getElementById("filter-city");
    if (!select) return;
    const selected = select.value;
    const cities = [...new Set(allListings.map(l => l.city).filter(Boolean))].sort((a, b) => a.localeCompare(b, "tr"));
    select.replaceChildren(new Option("Tüm iller", ""), ...cities.map(city => new Option(city, city)));
    if (cities.includes(selected)) select.value = selected;
}

function applyFilters() {
    const user = getLoggedInUser();
    const isMine = l => Boolean(user) && (l.created_by === user.id || l.matched_donor_id === user.id);

    document.querySelectorAll(".main-filter-btn").forEach(button => {
        const filter = button.dataset.filter;
        button.setAttribute("aria-pressed", String(filter === currentMainFilter));
        if (filter === "my-listings") button.style.display = user && user.role !== "admin" ? "" : "none";
    });

    const byType = {
        "my-listings": isMine,
        "other-needs": l => l.listing_type === "need",
        "donations": l => l.listing_type === "donation"
    }[currentMainFilter] || (() => true);
    const value = id => (document.getElementById(id)?.value || "").trim();
    const query = value("search-input").toLocaleLowerCase("tr");
    const category = value("filter-category");
    const city = value("filter-city");

    displayListings(allListings.filter(l =>
        byType(l)
        && (!category || l.category === category)
        && (!city || l.city === city)
        && (!query || [l.title, l.description, l.category, l.creator_name, l.city, l.district]
            .some(text => text && text.toLocaleLowerCase("tr").includes(query)))
    ));
}

async function matchListing(listingId) {
    const user = getLoggedInUser();
    const listing = allListings.find(l => l.id === listingId);
    if (!listing) return;

    if (listing.listing_type === "donation") {
        if (!user || user.role !== "disabled") {
            showToast("Bağış ilanlarını talep etmek için engelli üye girişi yapmanız gerekmektedir.", "danger");
            return;
        }
        if (!user.is_verified) {
            showToast("İlanı talep edebilmek için raporunuzun yönetici tarafından onaylanması gerekir.", "danger");
            return;
        }

        const claimModalBackdrop = document.getElementById("claim-modal");
        const claimListingId = document.getElementById("claim-listing-id");
        const claimName = document.getElementById("claim-name");

        if (claimModalBackdrop && claimListingId) {
            claimListingId.value = listingId;
            if (claimName) claimName.value = user.name;
            const claimPhone = document.getElementById("claim-phone");
            const claimAddress = document.getElementById("claim-address");
            if (claimPhone && !claimPhone.value && user.phone) claimPhone.value = user.phone;
            if (claimAddress && !claimAddress.value && user.address) claimAddress.value = user.address;

            claimModalBackdrop.style.display = "flex";
            setTimeout(() => {
                claimModalBackdrop.style.opacity = "1";
                claimModalBackdrop.style.pointerEvents = "auto";
                const content = document.getElementById("claim-modal-content");
                if (content) content.classList.remove("scale-95", "opacity-0");
            }, 10);
        }
        return;
    }
}

// İşlemden sonra kişi, sıradaki adımın yazdığı ilana götürülür
function showOwnListing(listingId) {
    clearFilters();
    setMainFilter("my-listings");
    focusListing(`listing-${listingId}`);
}

function focusListing(cardId) {
    const card = document.getElementById(cardId);
    if (!card) return;
    card.focus({ preventScroll: true });
    card.scrollIntoView({ block: "center" });
}

// Ana sayfadan seçilen ilan (/listings-view#listing-3), liste yüklenince öne getirilir
function focusLinkedListing() {
    const cardId = window.location.hash.slice(1);
    if (!/^listing-\d+$/.test(cardId)) return;
    history.replaceState(null, "", window.location.pathname + window.location.search);
    focusListing(cardId);
}

async function submitMatchRequest(listingId, payload) {
    try {
        const response = await fetch(`/api/listings/${listingId}/match`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRF-Token": getCsrfToken()
            },
            body: JSON.stringify(payload)
        });

        const data = await response.json();

        if (response.ok) {
            showToast(data.message || "Eşleşme başarıyla tamamlandı.");
        } else {
            showToast(data.error || "Eşleşme başarısız oldu.", "danger");
        }
        await loadListings();
        return response.ok;
    } catch (err) {
        showToast("Sunucu ile bağlantı hatası.", "danger");
        return false;
    }
}

async function sendMatchDecision(listingId, action, payload) {
    try {
        const response = await fetch(`/api/listings/${listingId}/${action}`, {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-CSRF-Token": getCsrfToken() },
            body: JSON.stringify(payload)
        });
        const data = await response.json();
        showToast(data.message || data.error || "İşlem tamamlanamadı.", response.ok ? "success" : "danger");
        loadListings();
        return response.ok;
    } catch (err) {
        showToast("Sunucu ile bağlantı hatası.", "danger");
        return false;
    }
}

function declineMatch(listingId, donorId) {
    if (!confirm("Bu gönderiyi istemediğinizden emin misiniz? İlanınız yeniden yayınlanır.")) return;
    sendMatchDecision(listingId, "decline-match", { donor_id: donorId });
}

async function cancelMatch(listingId) {
    if (!confirm("Bu işlemi iptal etmek istediğinizden emin misiniz? İlan tekrar yayınlanacaktır.")) return;

    try {
        const response = await fetch(`/api/listings/${listingId}/cancel`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRF-Token": getCsrfToken()
            },
            body: JSON.stringify({})
        });

        const data = await response.json();

        if (response.ok) {
            showToast(data.message || "İptal işlemi başarıyla gerçekleştirildi.");
            loadListings();
        } else {
            showToast(data.error || "İşlem başarısız oldu.", "danger");
        }
    } catch (err) {
        showToast("Sunucu ile bağlantı hatası.", "danger");
    }
}

async function closeListing(listingId) {
    if (!confirm("Eşya teslim edildi mi? Onayladığınızda ilan kapanır, telefon ve adres silinir.")) return;

    try {
        const response = await fetch(`/api/listings/${listingId}/close`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRF-Token": getCsrfToken()
            },
            body: JSON.stringify({})
        });

        const data = await response.json();

        if (response.ok) {
            showToast(data.message || "Dayanışma tamamlandı olarak işaretlendi!");
            loadListings();
        } else {
            showToast(data.error || "İşlem tamamlanamadı.", "danger");
        }
    } catch (err) {
        showToast("Sunucu ile bağlantı hatası.", "danger");
    }
}

async function deleteListing(listingId) {
    if (!confirm('Bu ilanı tamamen kaldırmak istediğinizden emin misiniz? Bu işlem geri alınamaz.')) return;
    try {
        const response = await fetch(`/api/listings/${listingId}`, {
            method: 'DELETE',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRF-Token': getCsrfToken()
            },
            body: JSON.stringify({})
        });
        const data = await response.json();
        if (response.ok) {
            showToast(data.message || 'İlan başarıyla kaldırıldı.');
            loadListings();
        } else {
            showToast(data.error || 'İlan silinemedi.', 'danger');
        }
    } catch (err) {
        showToast('Sunucu ile bağlantı hatası.', 'danger');
    }
}

// --- FOTOĞRAFTAN İLAN: bağışçı düğmeye basınca taslak hazırlanır, yazdıklarının üzerine yazılmaz ---
function showPhotoDraftStatus(message, level = "") {
    const box = document.getElementById("photo-draft-status");
    if (!box) return;
    box.hidden = !message;
    box.className = `note ${level}`;
    box.textContent = message;
}

function setupPhotoDraft(imageInput) {
    const button = document.getElementById("btn-photo-draft");
    if (!button) return;
    button.addEventListener("click", async () => {
        const file = imageInput.files[0];
        if (!file) return;
        button.disabled = true;
        showPhotoDraftStatus("Fotoğrafa bakılıyor, birkaç saniye sürebilir.");
        const formData = new FormData();
        formData.append("image", file);
        try {
            const response = await fetch("/api/listings/photo-draft", {
                method: "POST",
                headers: { "X-CSRF-Token": getCsrfToken() },
                body: formData
            });
            const draft = await response.json();
            if (imageInput.files[0] !== file) return; // Beklerken fotoğraf değişti
            if (!response.ok) {
                showPhotoDraftStatus(draft.error || "Fotoğraf okunamadı. Bilgileri kendiniz yazabilirsiniz.", "note--warn");
                return;
            }
            applyPhotoDraft(draft);
        } catch (err) {
            showPhotoDraftStatus("Bağlantı kurulamadı. Bilgileri kendiniz yazabilirsiniz.", "note--warn");
        } finally {
            button.disabled = false;
        }
    });
}

function applyPhotoDraft(draft) {
    const messages = [];
    if (draft.recognized) {
        const device = Object.entries(deviceSchema()).find(([, item]) => item.label.toLocaleLowerCase("tr") === draft.title.toLocaleLowerCase("tr"));
        const select = document.getElementById("listing-device");
        if (device && select && !select.value) {
            select.value = device[0];
            select.dispatchEvent(new Event("change"));
        }
        const values = { "listing-title": draft.title, "listing-description": draft.description, "listing-category": draft.category };
        Object.entries(values).forEach(([id, value]) => {
            const field = document.getElementById(id);
            if (field && value && !field.value.trim()) field.value = value;
        });
        messages.push(draft.certain
            ? `Fotoğrafta gördüğümüz: ${draft.title}. Doğru mu, kontrol edin.`
            : `Emin değiliz ama ${draft.title} olabilir. Lütfen kontrol edin.`);
        messages.push(`Şunları açıklamaya siz ekleyin: ${draft.questions.join(" ")}`);
    } else {
        messages.push("Ürünü fotoğraftan tanıyamadık. Bilgileri kendiniz yazabilirsiniz.");
    }
    if (draft.person_visible) {
        messages.push("Fotoğrafta bir kişi görünüyor. İlan herkese açık olduğu için yalnızca ürünün göründüğü bir fotoğraf seçin.");
    }
    showPhotoDraftStatus(messages.join(" "), draft.recognized && !draft.person_visible ? "note--ok" : "note--warn");
}

function setupListingForm() {
    const openModalBtn = document.getElementById("btn-new-listing");
    const closeModalBtn = document.getElementById("btn-close-modal");
    const cancelModalBtn = document.getElementById("btn-cancel-modal");
    const modalBackdrop = document.getElementById("new-listing-modal");
    const form = document.getElementById("form-new-listing");

    const imageInput = document.getElementById("listing-image");
    const uploadBox = document.getElementById("image-upload-box");
    const previewBox = document.getElementById("image-preview-box");
    const previewImg = document.getElementById("image-preview-img");
    const removeImgBtn = document.getElementById("btn-remove-image");

    const user = getLoggedInUser();

    if (openModalBtn) {
        openModalBtn.style.display = (user && user.role === "donor") ? "inline-flex" : "none";
    }

    setupDeviceQuestions("listing", "offer");
    setupDeviceQuestions("need", "need");

    const openNeedBtn = document.getElementById("btn-new-need");
    if (openNeedBtn) {
        openNeedBtn.style.display = (user && user.role === "disabled") ? "inline-flex" : "none";
    }

    const openModal = () => {
        modalBackdrop.style.display = "flex";
        setTimeout(() => {
            modalBackdrop.style.opacity = "1";
            modalBackdrop.style.pointerEvents = "auto";
            const content = document.getElementById("new-listing-modal-content");
            if (content) content.classList.remove("scale-95", "opacity-0");
        }, 10);
    };

    const closeModal = () => {
        const content = document.getElementById("new-listing-modal-content");
        if (content) content.classList.add("scale-95", "opacity-0");
        modalBackdrop.style.opacity = "0";
        modalBackdrop.style.pointerEvents = "none";
        setTimeout(() => {
            modalBackdrop.style.display = "none";
            if (form) form.reset();
            document.getElementById("listing-specs").replaceChildren();
            if (removeImgBtn) removeImgBtn.click();
        }, 300);
    };

    if (openModalBtn && modalBackdrop) openModalBtn.addEventListener("click", openModal);
    if (closeModalBtn && modalBackdrop) closeModalBtn.addEventListener("click", closeModal);

    // Ana sayfadaki "ilan aç" düğmesinden gelindiyse form doğrudan açılır
    if (user && new URLSearchParams(window.location.search).has("yeni")) {
        window.history.replaceState(null, "", window.location.pathname);
        const opener = { donor: openModalBtn, disabled: openNeedBtn }[user.role];
        if (opener) setTimeout(() => opener.click(), 0);
    }
    if (cancelModalBtn && modalBackdrop) cancelModalBtn.addEventListener("click", closeModal);

    if (modalBackdrop) {
        modalBackdrop.addEventListener("click", (e) => {
            if (e.target === modalBackdrop) closeModal();
        });
    }

    if (imageInput && uploadBox && previewBox && previewImg && removeImgBtn) {
        imageInput.addEventListener("change", (e) => {
            const file = e.target.files[0];
            if (file && file.size > 5 * 1024 * 1024) {
                showToast("İlan görseli en fazla 5 MB olabilir.", "danger");
                imageInput.value = "";
                return;
            }
            if (file && file.type.startsWith('image/')) {
                const reader = new FileReader();
                reader.onload = (ev) => {
                    previewImg.src = ev.target.result;
                    uploadBox.classList.add("hidden");
                    previewBox.classList.remove("hidden");
                };
                reader.readAsDataURL(file);
            }
        });

        uploadBox.addEventListener("dragover", (e) => {
            e.preventDefault();
            uploadBox.classList.add("is-over");
        });

        uploadBox.addEventListener("dragleave", () => {
            uploadBox.classList.remove("is-over");
        });

        uploadBox.addEventListener("drop", (e) => {
            e.preventDefault();
            uploadBox.classList.remove("is-over");
            const file = e.dataTransfer.files[0];
            if (file && file.size > 5 * 1024 * 1024) {
                showToast("İlan görseli en fazla 5 MB olabilir.", "danger");
                imageInput.value = "";
                return;
            }
            if (file && file.type.startsWith('image/')) {
                imageInput.files = e.dataTransfer.files;
                const reader = new FileReader();
                reader.onload = (ev) => {
                    previewImg.src = ev.target.result;
                    uploadBox.classList.add("hidden");
                    previewBox.classList.remove("hidden");
                };
                reader.readAsDataURL(file);
            }
        });

        setupPhotoDraft(imageInput);
        removeImgBtn.addEventListener("click", () => {
            showPhotoDraftStatus("");
            imageInput.value = "";
            previewImg.removeAttribute("src");
            previewBox.classList.add("hidden");
            uploadBox.classList.remove("hidden");
        });
    }

    if (form) {
        form.addEventListener("submit", async (e) => {
            e.preventDefault();
            const activeUser = getLoggedInUser();
            if (!activeUser || activeUser.role !== "donor") {
                showToast("Sadece bağışçı rolüne sahip kullanıcılar bağış ilanı açabilir.", "danger");
                return;
            }

            const title = document.getElementById("listing-title").value;
            const category = document.getElementById("listing-category").value;
            const description = document.getElementById("listing-description").value;
            const cityEl = document.getElementById("listing-city");
            const districtEl = document.getElementById("listing-district");

            const formData = new FormData();
            formData.append("title", title);
            formData.append("category", category);
            formData.append("description", description);
            formData.append("listing_type", "donation");
            appendDevice(formData, "listing");
            if (cityEl && cityEl.value.trim()) formData.append("city", cityEl.value.trim());
            if (districtEl && districtEl.value.trim()) formData.append("district", districtEl.value.trim());

            if (imageInput && imageInput.files.length > 0) {
                formData.append("image", imageInput.files[0]);
            }

            showToast("İlan oluşturuluyor, lütfen bekleyin...", "warning");

            try {
                const response = await fetch("/api/listings", {
                    method: "POST",
                    headers: { "X-CSRF-Token": getCsrfToken() },
                    body: formData
                });

                const data = await response.json();

                if (response.ok) {
                    showToast(data.message || "Bağış ilanınız başarıyla oluşturuldu.");
                    closeModal();
                    loadListings();
                } else {
                    showToast(data.error || "İlan oluşturulamadı.", "danger");
                }
            } catch (err) {
                showToast("Sunucu ile bağlantı hatası.", "danger");
            }
        });
    }

    const needModalBackdrop = document.getElementById("new-need-modal");
    const closeNeedBtn = document.getElementById("btn-close-need-modal");
    const cancelNeedBtn = document.getElementById("btn-cancel-need-modal");
    const needForm = document.getElementById("form-new-need");

    const openNeedModal = () => {
        const activeUser = getLoggedInUser();
        if (activeUser) {
            const pEl = document.getElementById("need-phone");
            const aEl = document.getElementById("need-address");
            if (pEl && !pEl.value && activeUser.phone) pEl.value = activeUser.phone;
            if (aEl && !aEl.value && activeUser.address) aEl.value = activeUser.address;
        }
        needModalBackdrop.style.display = "flex";
        setTimeout(() => {
            needModalBackdrop.style.opacity = "1";
            needModalBackdrop.style.pointerEvents = "auto";
            const content = document.getElementById("new-need-modal-content");
            if (content) content.classList.remove("scale-95", "opacity-0");
        }, 10);
    };

    const closeNeedModalFunc = () => {
        const content = document.getElementById("new-need-modal-content");
        if (content) content.classList.add("scale-95", "opacity-0");
        needModalBackdrop.style.opacity = "0";
        needModalBackdrop.style.pointerEvents = "none";
        setTimeout(() => {
            needModalBackdrop.style.display = "none";
            if (needForm) needForm.reset();
            document.getElementById("need-specs").replaceChildren();
        }, 300);
    };

    if (openNeedBtn && needModalBackdrop) openNeedBtn.addEventListener("click", openNeedModal);
    if (closeNeedBtn && needModalBackdrop) closeNeedBtn.addEventListener("click", closeNeedModalFunc);
    if (cancelNeedBtn && needModalBackdrop) cancelNeedBtn.addEventListener("click", closeNeedModalFunc);

    if (needModalBackdrop) {
        needModalBackdrop.addEventListener("click", (e) => {
            if (e.target === needModalBackdrop) closeNeedModalFunc();
        });
    }

    if (needForm) {
        needForm.addEventListener("submit", async (e) => {
            e.preventDefault();
            const activeUser = getLoggedInUser();
            if (!activeUser || activeUser.role !== "disabled") {
                showToast("Bu işlem için ihtiyaç sahibi girişi gereklidir.", "danger");
                return;
            }

            const city = document.getElementById("need-city").value;
            const district = document.getElementById("need-district").value;
            const phone = document.getElementById("need-phone").value;
            const address = document.getElementById("need-address").value;
            const categoryEl = document.getElementById("need-category");
            const titleEl = document.getElementById("need-title");
            const category = (categoryEl && categoryEl.value.trim()) ? categoryEl.value.trim() : "Genel İhtiyaç";
            const description = document.getElementById("need-description").value;
            const title = (titleEl && titleEl.value.trim()) ? titleEl.value.trim() : `${category} İhtiyacı`;

            const formData = new FormData();
            formData.append("title", title);
            formData.append("category", category);
            formData.append("description", description);
            formData.append("listing_type", "need");
            appendDevice(formData, "need");
            formData.append("city", city);
            formData.append("district", district);
            formData.append("contact_phone", phone);
            formData.append("contact_address", address);

            showToast("İhtiyaç talebiniz kaydediliyor...", "warning");

            try {
                const response = await fetch("/api/listings", {
                    method: "POST",
                    headers: { "X-CSRF-Token": getCsrfToken() },
                    body: formData
                });

                const data = await response.json();

                if (response.ok) {
                    showToast(data.message || "İhtiyaç talebiniz oluşturuldu.");
                    closeNeedModalFunc();
                    loadListings();
                } else {
                    showToast(data.error || "İlan oluşturulamadı.", "danger");
                }
            } catch (err) {
                showToast("Sunucu ile bağlantı hatası.", "danger");
            }
        });
    }

    const claimModalBackdrop = document.getElementById("claim-modal");
    const closeClaimBtn = document.getElementById("btn-close-claim-modal");
    const cancelClaimBtn = document.getElementById("btn-cancel-claim-modal");
    const claimForm = document.getElementById("form-claim-listing");

    const closeClaimModalFunc = () => {
        const content = document.getElementById("claim-modal-content");
        if (content) content.classList.add("scale-95", "opacity-0");
        if (claimModalBackdrop) {
            claimModalBackdrop.style.opacity = "0";
            claimModalBackdrop.style.pointerEvents = "none";
            setTimeout(() => {
                claimModalBackdrop.style.display = "none";
                if (claimForm) claimForm.reset();
            }, 300);
        }
    };

    if (closeClaimBtn && claimModalBackdrop) closeClaimBtn.addEventListener("click", closeClaimModalFunc);
    if (cancelClaimBtn && claimModalBackdrop) cancelClaimBtn.addEventListener("click", closeClaimModalFunc);

    if (claimModalBackdrop) {
        claimModalBackdrop.addEventListener("click", (e) => {
            if (e.target === claimModalBackdrop) closeClaimModalFunc();
        });
    }

    if (claimForm) {
        claimForm.addEventListener("submit", (e) => {
            e.preventDefault();
            const listingId = document.getElementById("claim-listing-id").value;
            const claimerName = document.getElementById("claim-name").value;
            const claimerPhone = document.getElementById("claim-phone").value;
            const claimerAddress = document.getElementById("claim-address").value;

            closeClaimModalFunc();
            submitMatchRequest(listingId, {
                claimer_name: claimerName,
                claimer_phone: claimerPhone,
                claimer_address: claimerAddress
            });
        });
    }
}

async function loadMyReports() {
    const container = document.getElementById("my-reports-status");
    const listEl = document.getElementById("my-reports-list");
    const user = getLoggedInUser();
    if (!container || !listEl || !user || user.role !== "disabled") return;

    try {
        const res = await fetch("/api/reports/my");
        if (!res.ok) return;
        const data = await res.json();
        const reports = data.reports || [];
        if (reports.length === 0) {
            container.style.display = "none";
            return;
        }
        container.style.display = "block";
        const statusMap = {
            pending: "İncelemede",
            verified: "Onaylandı",
            unverified: "Reddedildi",
            insufficient_document: "Yetersiz Belge"
        };
        listEl.innerHTML = reports.map(r => `
            <div class="record">
                <div class="record-head">
                    <strong>Başvuru ${Number(r.id)}</strong>
                    <span>${escapeHtml(statusMap[r.status] || r.status)}</span>
                </div>
                <div class="muted">${escapeHtml(r.user_notice)}</div>
            </div>
        `).join("");
    } catch (err) {
        // Sessiz geç
    }
}

const DOC_CLASS_LABELS = {
    TC_ID_FRONT: "T.C. Kimlik Kartı (Ön Yüz)",
    TC_ID_BACK: "T.C. Kimlik Kartı (Arka Yüz)",
    DISABILITY_REPORT: "Engelli Sağlık Kurulu Raporu",
    PASSPORT: "Pasaport",
    DRIVER_LICENSE: "Sürücü Belgesi",
    OTHER_DOCUMENT: "Diğer Belge",
    UNKNOWN: "Belirsiz Görsel",
    UNREADABLE: "Okunamayan Belge"
};

const CONSISTENCY_LABELS = {
    pending: "Bekliyor",
    MATCH: "Bilgiler tutarlı",
    MISMATCH: "Bilgiler uyuşmuyor",
    INCOMPLETE: "Eksik bilgi var",
    UNREADABLE: "Okunamadı",
    MANUAL_REVIEW: "Yönetici bakmalı"
};

const OFFICIAL_VERIFICATION_LABELS = {
    pending_manual_review: "Yönetici incelemesi bekliyor",
    verified: "Onaylandı",
    unverified: "Doğrulanamadı",
    insufficient_document: "Belge yetersiz"
};

// "Rapor onayı" başlığındaki özet; yalnızca kullanıcının bir şey yapması gerektiğinde açık gelir
function updateVerificationSummary(state) {
    const banner = document.getElementById("verification-banner");
    const tag = document.getElementById("verification-state");
    const hint = document.getElementById("verification-hint");
    if (!banner || !tag || !hint) return;
    const [variant, label, text, open] = {
        verified: ["tag--ok", "Onaylandı", "Bağış talep edebilirsiniz.", false],
        pending_manual_review: ["tag--wait", "İncelemede", "Raporunuzu yönetici inceliyor. Karar verilince burada görürsünüz.", false],
        unverified: ["tag--bad", "Doğrulanamadı", "Rapor bilgilerinizi kontrol edip yeniden başvurun.", true],
        insufficient_document: ["tag--bad", "Belge yetersiz", "Barkodunuzu veya raporunuzu kontrol edip yeniden başvurun.", true]
    }[state] || ["tag--wait", "Onay gerekiyor", "Bağış talep edebilmek için raporunuzu onaylatın.", true];
    tag.className = `tag ${variant}`;
    tag.textContent = label;
    hint.textContent = text;
    banner.open = open;
}

function updateDocStepUI(stepNumber, state) {
    const item = document.querySelector(`#doc-processing-steps li[data-step="${stepNumber}"]`);
    if (!item) return;
    const icon = item.querySelector("i");
    item.classList.remove("is-active", "is-done", "is-warning", "is-error");

    const [stateClass, iconClass] = {
        active: ["is-active", "fa-solid fa-spinner fa-spin"],
        completed: ["is-done", "fa-solid fa-circle-check"],
        warning: ["is-warning", "fa-solid fa-triangle-exclamation"],
        error: ["is-error", "fa-solid fa-circle-xmark"]
    }[state] || ["", "fa-regular fa-circle"];
    if (stateClass) item.classList.add(stateClass);
    if (icon) icon.className = iconClass;
}

function resetDocStepsUI() {
    for (let i = 1; i <= 6; i++) updateDocStepUI(i, "idle");
    const resultBanner = document.getElementById("doc-result-banner");
    if (resultBanner) {
        resultBanner.style.display = "none";
        resultBanner.textContent = "";
    }
}

function showDocResultBanner(message, level = "info") {
    const banner = document.getElementById("doc-result-banner");
    if (!banner) return;
    const variants = { success: "note--ok", warning: "note--warn", danger: "note--danger" };
    banner.className = `note ${variants[level] || ""}`;
    banner.style.display = "block";
    banner.textContent = message;
}

async function loadMyDocumentApplications() {
    const container = document.getElementById("my-doc-applications-status");
    const listEl = document.getElementById("my-doc-applications-list");
    const user = getLoggedInUser();
    if (!container || !listEl || !user || user.role !== "disabled") return;

    try {
        const res = await fetch("/api/documents/applications/my");
        if (!res.ok) return;
        const data = await res.json();
        const apps = data.applications || [];
        const latest = apps.reduce((newest, a) => (!newest || a.id > newest.id ? a : newest), null);
        if (latest && !user.is_verified) updateVerificationSummary(latest.official_verification_status);
        if (apps.length === 0) {
            container.style.display = "none";
            return;
        }
        container.style.display = "block";
        listEl.innerHTML = apps.map(a => {
            const docBadges = ["disability_report"].map(slot => {
                const d = a.documents && a.documents[slot];
                if (!d) return "";
                const label = DOC_CLASS_LABELS[d.predicted_class] || d.predicted_class;
                const pct = Math.round((d.classification_confidence || 0) * 100);
                return `<li>${escapeHtml(label)} <span class="muted">(%${pct} eşleşme)</span></li>`;
            }).join("");

            return `
            <div class="record">
                <div class="record-head">
                    <strong>Başvuru ${Number(a.id)}</strong>
                    <span>${escapeHtml(OFFICIAL_VERIFICATION_LABELS[a.official_verification_status] || a.official_verification_status)}</span>
                    <span class="muted">${a.verification_channel === "barcode"
                        ? "Barkodla"
                        : `Ön kontrol: ${escapeHtml(CONSISTENCY_LABELS[a.document_consistency_status] || a.document_consistency_status)}`}</span>
                </div>
                ${docBadges ? `<ul>${docBadges}</ul>` : ""}
                ${a.user_message ? `<div class="muted">${escapeHtml(a.user_message)}</div>` : ""}
            </div>`;
        }).join("");
    } catch (err) {
        // Sessiz geç
    }
}

// --- KVKK UYUMLU 3-BELGELİ OTOMATİK TANIMA & TUTARLILIK KONTROLÜ ---
async function setupVerificationForm() {
    const banner = document.getElementById("verification-banner");
    const form = document.getElementById("form-document-verification");
    const consentCheckbox = document.getElementById("report-consent-checkbox");
    const noticeCheckbox = document.getElementById("report-notice-checkbox");
    const limitsHintEl = document.getElementById("doc-limits-hint");
    const processingPanel = document.getElementById("doc-processing-panel");

    const barcodeInput = document.getElementById("report-barcode");
    const tcInput = document.getElementById("report-tc");
    const reportInput = document.getElementById("doc-disability-report");

    const user = getLoggedInUser();
    if (banner) {
        banner.style.display = (user && user.role === "disabled") ? "block" : "none";
        updateVerificationSummary(user && user.is_verified ? "verified" : "missing");
    }
    if (!user || user.role !== "disabled") return;

    let docLimits = {
        max_image_bytes: 10 * 1024 * 1024,
        max_pdf_bytes: 20 * 1024 * 1024,
        max_pdf_pages: 10
    };

    try {
        const cfgRes = await fetch("/api/documents/config");
        if (cfgRes.ok) {
            docLimits = await cfgRes.json();
            if (limitsHintEl) {
                const imgMb = Math.round(docLimits.max_image_bytes / (1024 * 1024));
                const pdfMb = Math.round(docLimits.max_pdf_bytes / (1024 * 1024));
                limitsHintEl.textContent =
                    `JPEG, JPG, PNG (en fazla ${imgMb} MB) veya PDF (en fazla ${pdfMb} MB, ${docLimits.max_pdf_pages} sayfa).`;
            }
        }
    } catch (err) {
        // Varsayılan sınırlar kullanılır; asıl denetim sunucudadır
    }

    // Barkodu olan kullanıcıdan dosya istenmez
    const channelInputs = document.querySelectorAll('input[name="report-channel"]');
    const usesBarcode = () => document.querySelector('input[name="report-channel"]:checked').value === "barcode";
    const syncChannel = () => {
        const barcode = usesBarcode();
        document.getElementById("report-barcode-fields").style.display = barcode ? "grid" : "none";
        document.getElementById("report-upload-fields").style.display = barcode ? "none" : "block";
        barcodeInput.required = tcInput.required = barcode;
        reportInput.required = !barcode;
    };
    channelInputs.forEach(input => input.addEventListener("change", syncChannel));
    syncChannel();

    loadMyDocumentApplications();
    loadMyReports();

    const bindFileLabel = (inputEl, statusId) => {
        const statusEl = document.getElementById(statusId);
        if (!inputEl || !statusEl) return;
        inputEl.addEventListener("change", () => {
            if (inputEl.files.length > 0) {
                const f = inputEl.files[0];
                const sizeMb = (f.size / (1024 * 1024)).toFixed(2);
                statusEl.textContent = `${f.name} (${sizeMb} MB)`;
                statusEl.className = "hint is-ok";
            } else {
                statusEl.textContent = "";
                statusEl.className = "hint";
            }
        });
    };

    bindFileLabel(reportInput, "doc-disability-report-status");

    if (form) {
        form.addEventListener("submit", async (e) => {
            e.preventDefault();
            const activeUser = getLoggedInUser();
            if (!activeUser || activeUser.role !== "disabled") {
                showToast("Bu işlem için ihtiyaç sahibi girişi gereklidir.", "danger");
                return;
            }
            if (!consentCheckbox || !consentCheckbox.checked) {
                showToast("Raporunuzu inceleyebilmemiz için açık rızanız gerekiyor.", "danger");
                return;
            }

            const submitButton = document.getElementById("btn-submit-documents");
            if (usesBarcode()) {
                submitButton.disabled = true;
                try {
                    const response = await fetch("/api/documents/applications", {
                        method: "POST",
                        headers: { "Content-Type": "application/json", "X-CSRF-Token": getCsrfToken() },
                        body: JSON.stringify({
                            notice_read: noticeCheckbox.checked,
                            consent_accepted: true,
                            barcode: barcodeInput.value,
                            tc_no: tcInput.value
                        })
                    });
                    const data = await response.json();
                    if (!response.ok) {
                        showToast(data.error || "Başvuru gönderilemedi.", "danger");
                        return;
                    }
                    form.reset();
                    syncChannel();
                    showToast(data.message || "Başvurunuz yöneticiye iletildi.");
                    loadMyDocumentApplications();
                    loadListings();
                } catch (err) {
                    showToast("Sunucu ile bağlantı hatası.", "danger");
                } finally {
                    submitButton.disabled = false;
                }
                return;
            }

            const slotFiles = [
                { slot: "disability_report", input: reportInput, statusId: "doc-disability-report-status", label: "Sağlık raporu" }
            ];

            for (const item of slotFiles) {
                if (!item.input || item.input.files.length === 0) {
                    showToast(`Lütfen ${item.label} dosyasını seçin.`, "danger");
                    return;
                }
                const f = item.input.files[0];
                const isPdf = f.name.toLowerCase().endsWith(".pdf");
                const maxBytes = isPdf ? docLimits.max_pdf_bytes : docLimits.max_image_bytes;
                if (f.size > maxBytes) {
                    const maxMb = Math.round(maxBytes / (1024 * 1024));
                    showToast(`${item.label}: Dosya boyutu en fazla ${maxMb} MB olabilir.`, "danger");
                    return;
                }
            }

            const submitBtn = document.getElementById("btn-submit-documents");
            if (submitBtn) submitBtn.disabled = true;
            if (processingPanel) processingPanel.style.display = "block";
            resetDocStepsUI();
            updateDocStepUI(1, "active");

            try {
                const createRes = await fetch("/api/documents/applications", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRF-Token": getCsrfToken()
                    },
                    body: JSON.stringify({
                        notice_read: noticeCheckbox.checked,
                        consent_accepted: true
                    })
                });
                const createData = await createRes.json();
                if (!createRes.ok) {
                    updateDocStepUI(1, "error");
                    showDocResultBanner(createData.error || "Başvuru başlatılamadı.", "danger");
                    showToast(createData.error || "Başvuru başlatılamadı.", "danger");
                    return;
                }

                const applicationId = createData.application.id;
                let anyUploadIssue = false;

                for (const item of slotFiles) {
                    updateDocStepUI(1, "active");
                    updateDocStepUI(2, "active");
                    updateDocStepUI(3, "active");
                    updateDocStepUI(4, "active");

                    const formData = new FormData();
                    formData.append("slot", item.slot);
                    formData.append("file", item.input.files[0]);

                    const upRes = await fetch(`/api/documents/applications/${applicationId}/upload`, {
                        method: "POST",
                        headers: { "X-CSRF-Token": getCsrfToken() },
                        body: formData
                    });
                    const upData = await upRes.json();
                    const statusEl = document.getElementById(item.statusId);

                    if (!upRes.ok) {
                        anyUploadIssue = true;
                        updateDocStepUI(1, "error");
                        if (statusEl) {
                            statusEl.textContent = upData.error || "Yükleme reddedildi";
                            statusEl.className = "hint is-bad";
                        }
                        showDocResultBanner(upData.error || "Belge yüklenemedi.", "danger");
                        showToast(upData.error || "Belge yüklenemedi.", "danger");
                        return;
                    }

                    if (Array.isArray(upData.steps)) {
                        upData.steps.forEach(s => {
                            if (s.step >= 1 && s.step <= 4) {
                                updateDocStepUI(s.step, s.status === "warning" ? "warning" : "completed");
                            }
                        });
                    }

                    const doc = upData.document;
                    if (statusEl && doc) {
                        const clsLabel = DOC_CLASS_LABELS[doc.predicted_class] || doc.predicted_class;
                        const pct = Math.round((doc.classification_confidence || 0) * 100);
                        statusEl.textContent = `${clsLabel} (%${pct}). ${upData.message || ""}`;
                        if (doc.processing_status === "processed") {
                            statusEl.className = "hint is-ok";
                        } else {
                            anyUploadIssue = true;
                            statusEl.className = "hint is-warn";
                        }
                    }
                }

                // Adım 5 & 6: Belgeler arası tutarlılık kontrolü ve sonuç oluşturma
                updateDocStepUI(5, "active");
                updateDocStepUI(6, "active");

                const evalRes = await fetch(`/api/documents/applications/${applicationId}/evaluate`, {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRF-Token": getCsrfToken()
                    },
                    body: JSON.stringify({})
                });
                const evalData = await evalRes.json();

                if (!evalRes.ok) {
                    updateDocStepUI(5, "error");
                    updateDocStepUI(6, "error");
                    showDocResultBanner(evalData.error || "Belgeler karşılaştırılamadı.", "danger");
                    showToast(evalData.error || "Belgeler karşılaştırılamadı.", "danger");
                    return;
                }

                const cStatus = evalData.consistency && evalData.consistency.status;
                updateDocStepUI(5, cStatus === "MATCH" ? "completed" : "warning");
                updateDocStepUI(6, cStatus === "MATCH" ? "completed" : "warning");

                const bannerLevel = cStatus === "MATCH" ? "success" : (cStatus === "UNREADABLE" ? "danger" : "warning");
                showDocResultBanner(evalData.message || "Değerlendirme tamamlandı.", bannerLevel);
                showToast(evalData.message || "Değerlendirme tamamlandı.", cStatus === "MATCH" ? "success" : "warning");

                if (!anyUploadIssue && cStatus === "MATCH") {
                    form.reset();
                    syncChannel();
                }
                loadMyDocumentApplications();
                loadListings();
            } catch (err) {
                showDocResultBanner("Belge doğrulama servisine bağlanılamadı.", "danger");
                showToast("Belge doğrulama servisine bağlanılamadı.", "danger");
            } finally {
                if (submitBtn) submitBtn.disabled = false;
            }
        });
    }
}

// XSS Koruması için HTML Kaçış (Helper)
function escapeHtml(text) {
    if (text === null || text === undefined) return "";
    const map = {
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#039;'
    };
    return String(text).replace(/[&<>"']/g, function(m) { return map[m]; });
}

// Canlı Veri Takibi (Polling)
document.addEventListener("DOMContentLoaded", () => {
    setInterval(() => {
        if (document.visibilityState !== "visible") return;
        if (window.location.pathname !== "/listings-view") return;

        const claimModal = document.getElementById("claim-modal");
        const newNeedModal = document.getElementById("new-need-modal");
        const newDonationModal = document.getElementById("new-listing-modal");
        const voiceModal = document.getElementById("voice-assistant-modal");
        const ownModal = document.getElementById("own-modal");
        const complaintModal = document.getElementById("complaint-modal");

        const isAnyModalOpen =
            (claimModal && claimModal.style.display !== "none") ||
            (newNeedModal && newNeedModal.style.display !== "none") ||
            (newDonationModal && newDonationModal.style.display !== "none") ||
            (voiceModal && voiceModal.style.display !== "none") ||
            (ownModal && ownModal.style.display !== "none") ||
            (complaintModal && complaintModal.style.display !== "none");

        if (!isAnyModalOpen) {
            loadListings(true);
        }
    }, 5000);
});

// =========================================
// ORTAK TÜRKÇE SES YARDIMCILARI (CONTINUOUS STT + TTS)
// =========================================
// Metni kulağa uygun hale getirir: boşluk, işaret ve kısaltmalar okunmaz, telefon gruplar halinde söylenir
function speechText(text) {
    return String(text || "")
        .replace(/\b0(5\d{2})\s?(\d{3})\s?(\d{2})\s?(\d{2})\b/g, (_, ...parts) =>
            ["0", ...parts.slice(0, 4).map(part => part.replace(/^0+(?=\d)/, zeros => zeros.split("").join(" ") + " "))].join(", "))
        .replace(/\bNo\s*:\s*/g, "numara ")
        .replace(/\b(Daire|Kat)\s*:\s*/g, "$1 ")
        .replace(/[xX]{2,}/g, " ")
        .replace(/[_*•"“”()[\]{}<>|/\\:]+/g, " ")
        .replace(/\s+([.,!?])/g, "$1")
        .replace(/\s+/g, " ")
        .trim();
}

let currentUtterance = null;

function stopSpeaking() {
    currentUtterance = null;
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
}

function speakTurkish(text, onDone = null) {
    stopSpeaking();
    const spoken = speechText(text);
    if (!spoken || !("speechSynthesis" in window)) {
        if (onDone) onDone();
        return;
    }
    // Tarayıcılar uzun metni yarıda kesebildiği için cümle cümle okunur ("5. Sokak" bölünmez)
    const sentences = spoken.split(/(?<=[^\d\s][.!?])\s+/);
    const speakNext = () => {
        const sentence = sentences.shift();
        if (!sentence) {
            currentUtterance = null;
            if (onDone) onDone();
            return;
        }
        const utterance = new SpeechSynthesisUtterance(sentence);
        utterance.lang = "tr-TR";
        // Yarıda kesilen konuşmanın "bitti" bildirimi sonraki adımı başlatmasın
        const finish = () => {
            if (currentUtterance !== utterance) return;
            clearTimeout(guard);
            speakNext();
        };
        // Bazı tarayıcılar konuşma bitince haber vermez
        const guard = setTimeout(finish, 4000 + sentence.length * 110);
        utterance.onend = finish;
        utterance.onerror = finish;
        currentUtterance = utterance;
        window.speechSynthesis.speak(utterance);
    };
    speakNext();
}

// Konuşan kişi düşünmek için durabilir; tarayıcı dinlemeyi erken keserse oturum kaldığı yerden sürdürülür
const VOICE_START_WAIT_MS = 15000;
const VOICE_SILENCE_MS = 5000;

function createTurkishVoiceSession({ onInterim, onComplete, onError, silenceMs = VOICE_SILENCE_MS }) {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) return null;

    const recognition = new SpeechRecognition();
    recognition.lang = "tr-TR";
    recognition.interimResults = true;
    recognition.continuous = true;

    let committedFinal = "";
    let latestInterim = "";
    let running = false;   // Tarayıcı şu an dinliyor
    let finishing = false; // Süre doldu veya kişi bitirdi
    let closed = false;    // Sonuç verildi veya oturum iptal edildi
    let timer = null;

    const heard = () => `${committedFinal} ${latestInterim}`.trim();

    const complete = () => {
        if (closed) return;
        closed = true;
        clearTimeout(timer);
        if (onComplete) onComplete(heard());
    };

    const fail = (code) => {
        if (closed) return;
        closed = true;
        clearTimeout(timer);
        if (onError) onError(code);
    };

    const finish = () => {
        finishing = true;
        clearTimeout(timer);
        if (!running) return complete();
        try { recognition.stop(); } catch (_) { complete(); }
    };

    const listen = () => {
        if (closed || finishing) return;
        try {
            recognition.start();
            running = true;
        } catch (err) {
            fail("start_failed");
        }
    };

    recognition.onresult = (event) => {
        if (closed) return;
        let interim = "";
        for (let i = event.resultIndex; i < event.results.length; i++) {
            const piece = event.results[i][0].transcript;
            if (event.results[i].isFinal) {
                committedFinal = `${committedFinal} ${piece}`.trim();
            } else {
                interim += piece;
            }
        }
        latestInterim = interim.trim();
        if (heard() && !finishing) {
            clearTimeout(timer);
            timer = setTimeout(finish, silenceMs);
        }
        if (onInterim) onInterim(heard());
    };

    recognition.onerror = (event) => {
        // Sessizlik hata değildir; ardından gelen onend dinlemeyi sürdürür
        if (event.error !== "no-speech") fail(event.error);
    };

    recognition.onend = () => {
        running = false;
        if (closed) return;
        if (finishing) return complete();
        committedFinal = heard();
        latestInterim = "";
        setTimeout(listen, 250);
    };

    return {
        start: () => {
            stopSpeaking();
            timer = setTimeout(finish, VOICE_START_WAIT_MS);
            setTimeout(listen, 140);
        },
        stop: finish,
        // Pencere kapatıldığında yarım kalan konuşma işlenmez veya onay sayılmaz
        cancel: () => {
            closed = true;
            clearTimeout(timer);
            try { recognition.abort(); } catch (_) {}
        }
    };
}

// =========================================
// SESLİ KAYIT ASİSTANI (/auth/view)
// =========================================

// Söylenen rakamları parola için birleştirir; metin sunucuya gönderilmez
function spokenDigits(text) {
    const units = { "sıfır": 0, bir: 1, iki: 2, "üç": 3, "dört": 4, "beş": 5, "altı": 6, yedi: 7, sekiz: 8, dokuz: 9 };
    const tens = { on: 10, yirmi: 20, otuz: 30, "kırk": 40, elli: 50, "altmış": 60, "yetmiş": 70, seksen: 80, doksan: 90 };
    let digits = "";
    let number = null;
    const flush = () => {
        if (number !== null) digits += String(number);
        number = null;
    };
    for (const word of text.toLocaleLowerCase("tr-TR").split(/[^\p{L}\d]+/u).filter(Boolean)) {
        if (/^\d+$/.test(word)) {
            flush();
            digits += word;
        } else if (word === "yüz") {
            if (number > 1 && number < 10) number *= 100;
            else { flush(); number = 100; }
        } else if (word in tens) {
            if (number >= 100 && number % 100 === 0) number += tens[word];
            else { flush(); number = tens[word]; }
        } else if (word in units) {
            if (number >= 10 && number % 10 === 0 && units[word] > 0) number += units[word];
            else { flush(); number = units[word]; }
        }
    }
    flush();
    return digits;
}

// "Evet" için true, "hayır" için false, anlaşılmazsa null döndürür
function spokenYesNo(text) {
    const words = text.toLocaleLowerCase("tr-TR").split(/[^\p{L}]+/u);
    const has = (...stems) => words.some(word => stems.some(stem => word.startsWith(stem)));
    if (has("hayır", "yanlış", "değil", "olmaz", "istemiyorum", "etmiyorum", "okumadım")) return false;
    return has("evet", "doğru", "tamam", "onay", "kabul", "okudum", "olur") ? true : null;
}

function setupVoiceRegistration() {
    const modal = document.getElementById("voice-register-modal");
    const openBtn = document.getElementById("btn-open-voice-register");
    if (!openBtn || !modal) return;

    const byId = (id) => document.getElementById(id);
    const modalContent = byId("voice-register-modal-content");
    const micBtn = byId("btn-vreg-mic");
    const answerInput = byId("vreg-answer");
    const passwordInput = document.getElementById("vreg-password");
    const consentText = JSON.parse(byId("vreg-consent-source").textContent);
    const needsHelp = () => answers.role === "disabled";

    // Her adım tek soru sorar. "confirm" cevabı tekrar eder; "decision" adımında cevabın kendisi evet/hayırdır
    const steps = [
        {
            key: "role", short: true,
            ask: "Siteyi nasıl kullanacaksınız? İhtiyacım var veya destek olacağım deyin.",
            confirm: value => value === "disabled" ? "İhtiyacınız olduğu için kaydoluyorsunuz." : "Destek olmak için kaydoluyorsunuz."
        },
        { key: "name", short: true, ask: "Adınız ve soyadınız nedir?", confirm: value => `Adınız ${value}.` },
        {
            key: "phone",
            ask: "Cep telefonu numaranız nedir? Hesabınıza bu numarayla gireceksiniz.",
            confirm: value => `Numaranız ${value}.`
        },
        { key: "place", when: needsHelp, ask: "Hangi il ve ilçede yaşıyorsunuz?", confirm: value => `${value.split("/").reverse().join(", ")}.` },
        {
            key: "street", when: needsHelp,
            ask: "Mahallenizi, sokağınızı, kapı ve daire numaranızı söyleyin.",
            confirm: value => `Adresiniz ${value}.`
        },
        {
            key: "password", secret: true,
            ask: "Şimdi parolanızı belirleyelim. Yanınızda kimse yokken, en az 8 rakamı tek tek söyleyin. İsterseniz klavyeyle yazın."
        },
        {
            key: "notice", decision: true,
            ask: "Kişisel verilerinizi nasıl kullandığımızı anlatan aydınlatma metnini okudunuz mu?",
            refused: "Metni açıp okuduktan sonra mikrofona basın ve evet deyin."
        },
        {
            key: "consent", when: needsHelp, decision: true,
            ask: "Şu metni kabul ediyor musunuz?", detail: consentText,
            refused: "Bu onay olmadan ihtiyaç sahibi hesabı açamıyoruz. Fikriniz değişirse mikrofona basıp evet deyin."
        },
        {
            key: "finish", decision: true,
            ask: "Bütün bilgiler tamam. Hesabınız açılsın mı?",
            refused: "Hesap açılmadı. Bir cevabı değiştirmek için önceki soruya dönün."
        }
    ];

    let answers = {};
    let index = 0;
    let candidate = null;      // Doğru mu diye sorulan cevap
    let firstPassword = null;  // Sesle söylenen parola iki kez aynı duyulmalı
    let misses = 0;
    let session = null;
    let turn = 0;              // Eski konuşma ve isteklerin geç gelen cevabı yok sayılır

    const step = () => steps[index];
    const isDecision = () => Boolean(step().decision) || candidate !== null;
    const setStatus = (text) => { byId("vreg-status-text").textContent = text; };

    function stopEverything() {
        turn += 1;
        if (session) session.cancel();
        session = null;
        stopSpeaking();
        micBtn.classList.remove("listening");
        byId("vreg-mic-icon").className = "fa-solid fa-microphone";
    }

    function say(text, thenListen = true) {
        stopEverything();
        const mine = turn;
        setStatus("Soruyu dinleyin");
        speakTurkish(text, () => {
            if (mine !== turn) return;
            if (thenListen) listen();
            else setStatus("Hazır olunca mikrofona basın");
        });
    }

    function render() {
        const current = step();
        const visible = steps.filter(item => !item.when || item.when());
        byId("vreg-progress").textContent = `Soru ${visible.indexOf(current) + 1} / ${visible.length}`;
        byId("vreg-question").textContent = candidate !== null ? `${current.confirm(candidate)} Doğru mu?` : current.ask;
        byId("vreg-consent-text").hidden = !current.detail;
        byId("vreg-consent-text").textContent = current.detail || "";
        byId("vreg-notice-link").hidden = current.key !== "notice";
        byId("vreg-heard").textContent = "";
        byId("vreg-confirm").hidden = !isDecision();
        byId("vreg-typed").hidden = isDecision();
        byId("vreg-answer-label").textContent = current.secret ? "Klavyeyle yazın (en az 8 karakter)" : "Yazarak cevaplayın";
        answerInput.hidden = Boolean(current.secret);
        answerInput.value = "";
        passwordInput.hidden = !current.secret;
        passwordInput.value = "";
        byId("btn-vreg-back").hidden = index === 0;
    }

    function ask(prefix = "") {
        candidate = null;
        render();
        say([prefix, step().ask, step().detail].filter(Boolean).join(" "));
    }

    function goTo(next) {
        index = next;
        misses = 0;
        firstPassword = null;
        ask();
    }

    function move(direction) {
        let next = index + direction;
        while (steps[next] && steps[next].when && !steps[next].when()) next += direction;
        goTo(next);
    }

    function retry(message) {
        misses += 1;
        setStatus(message);
        // Art arda anlaşılmazsa kişi hazır olana kadar beklenir
        say(message, misses < 3);
    }

    function listen() {
        const mine = turn;
        const current = step();
        const created = createTurkishVoiceSession({
            silenceMs: isDecision() ? 1200 : (current.short ? 3500 : VOICE_SILENCE_MS),
            onInterim: (text) => {
                if (mine === turn && !current.secret) byId("vreg-heard").textContent = text;
            },
            onComplete: (text) => {
                if (mine !== turn) return;
                stopEverything();
                if (!text) return retry("Sizi duyamadım. Tekrar söyler misiniz?");
                handleSpoken(text);
            },
            onError: () => {
                if (mine !== turn) return;
                stopEverything();
                setStatus("Mikrofon açılamadı. Tarayıcının mikrofon iznini kontrol edin veya yazarak cevaplayın.");
            }
        });
        if (!created) {
            setStatus("Bu tarayıcı konuşmayı yazıya çeviremiyor. Yazarak cevaplayın.");
            return;
        }
        session = created;
        micBtn.classList.add("listening");
        byId("vreg-mic-icon").className = "fa-solid fa-stop";
        setStatus(isDecision() ? "Evet veya hayır deyin" : "Dinliyorum, acele etmeyin");
        created.start();
    }

    function handleSpoken(text) {
        if (isDecision()) {
            const decision = spokenYesNo(text);
            if (decision === null) return retry("Evet ya da hayır deyin.");
            return decide(decision);
        }
        if (step().secret) return handleSpokenPassword(text);
        parseAnswer(text, false);
    }

    function handleSpokenPassword(text) {
        const digits = spokenDigits(text);
        if (firstPassword === null) {
            if (digits.length < 8) return retry(`${digits.length} rakam duydum. En az 8 rakam söyleyin.`);
            firstPassword = digits;
            misses = 0;
            // Parola yüksek sesle tekrar edilmez; doğruluğu ikinci kez söyletilerek anlaşılır
            byId("vreg-question").textContent = "Aynı rakamları bir kez daha söyleyin.";
            return say(`${digits.length} rakam aldım. Doğru anladığımdan emin olmak için aynı rakamları bir kez daha söyleyin.`);
        }
        if (digits !== firstPassword) {
            firstPassword = null;
            byId("vreg-question").textContent = step().ask;
            return retry("İkisi aynı değildi. Parolanızı baştan söyleyin.");
        }
        answers.password = digits;
        move(1);
    }

    async function parseAnswer(text, typed) {
        const mine = turn;
        const { key } = step();
        setStatus("Cevabınız yazılıyor");
        try {
            const response = await fetch("/api/voice/register-parse", {
                method: "POST",
                headers: { "Content-Type": "application/json", "X-CSRF-Token": getCsrfToken() },
                body: JSON.stringify({ field: key, transcript: text })
            });
            const data = await response.json();
            if (mine !== turn) return;
            if (!response.ok) return setStatus(data.error || "Cevabınız alınamadı. Tekrar deneyin.");
            // Elle yazılan ad ve adres, tanınmayan bir biçimde olsa da kabul edilir
            const value = data.value || (typed && ["name", "place", "street"].includes(key) ? text : null);
            if (!value) return retry(data.message);
            misses = 0;
            candidate = value;
            render();
            say(`${step().confirm(value)} Doğru mu?`);
        } catch (err) {
            if (mine === turn) setStatus("Bağlantı kurulamadı. Tekrar deneyin.");
        }
    }

    function decide(isYes) {
        misses = 0;
        if (candidate !== null) {
            if (!isYes) return ask("Peki, tekrar soruyorum.");
            answers[step().key] = candidate;
            return move(1);
        }
        answers[step().key] = isYes;
        if (!isYes) return say(step().refused, false);
        if (step().key === "finish") return submitRegistration();
        move(1);
    }

    async function submitRegistration() {
        stopEverything();
        setStatus("Hesabınız açılıyor");
        try {
            const response = await fetch("/api/auth/register", {
                method: "POST",
                headers: { "Content-Type": "application/json", "X-CSRF-Token": getCsrfToken() },
                body: JSON.stringify({
                    name: answers.name,
                    role: answers.role,
                    phone: answers.phone,
                    address: needsHelp() ? `${answers.street}, ${answers.place}` : "",
                    password: answers.password,
                    notice_read: answers.notice === true,
                    health_consent: answers.consent === true,
                    auto_login: true
                })
            });
            const data = await response.json();
            if (!response.ok) {
                const message = data.error || "Hesap açılamadı.";
                showToast(message, "danger");
                // Düzeltilecek soruya dönülür
                const wrong = /parola/i.test(message) ? "password" : (/telefon/i.test(message) ? "phone" : null);
                if (!wrong) return say(message, false);
                goTo(steps.findIndex(item => item.key === wrong));
                return say(`${message} ${step().ask}`);
            }
            answers = {};
            if (data.csrf_token) setCsrfToken(data.csrf_token);
            localStorage.setItem("user", JSON.stringify(data.user));
            const goToListings = () => { window.location.href = "/listings-view"; };
            setStatus("Hesabınız açıldı");
            speakTurkish("Hesabınız açıldı. İlanlar sayfasına geçiyoruz.", goToListings);
        } catch (err) {
            setStatus("Bağlantı kurulamadı. Tekrar deneyin.");
        }
    }

    function openModal() {
        stopEverything();
        answers = {};
        byId("vreg-intro").hidden = false;
        byId("vreg-step").hidden = true;
        modal.style.display = "flex";
        setTimeout(() => {
            modal.style.opacity = "1";
            modal.style.pointerEvents = "auto";
            modalContent.classList.remove("scale-95", "opacity-0");
        }, 10);
    }

    function closeModal() {
        stopEverything();
        answers = {};
        firstPassword = null;
        candidate = null;
        passwordInput.value = "";
        modalContent.classList.add("scale-95", "opacity-0");
        modal.style.opacity = "0";
        modal.style.pointerEvents = "none";
        setTimeout(() => { modal.style.display = "none"; }, 300);
    }

    openBtn.addEventListener("click", openModal);
    byId("btn-close-vreg-modal").addEventListener("click", closeModal);
    modal.addEventListener("click", (e) => { if (e.target === modal) closeModal(); });
    byId("btn-vreg-start").addEventListener("click", () => {
        byId("vreg-intro").hidden = true;
        byId("vreg-step").hidden = false;
        goTo(0);
        byId("vreg-question").focus();
    });
    micBtn.addEventListener("click", () => {
        if (session) return session.stop();
        // Soru okunurken basılırsa beklemeden dinlemeye geçilir
        stopEverything();
        listen();
    });
    byId("btn-vreg-yes").addEventListener("click", () => { stopEverything(); decide(true); });
    byId("btn-vreg-no").addEventListener("click", () => { stopEverything(); decide(false); });
    byId("btn-vreg-back").addEventListener("click", () => {
        if (candidate !== null) ask();
        else move(-1);
    });
    byId("vreg-typed").addEventListener("submit", (e) => {
        e.preventDefault();
        stopEverything();
        if (step().secret) {
            if (passwordInput.value.length < 8) return say("Parola en az 8 karakter olmalı.", false);
            answers.password = passwordInput.value;
            return move(1);
        }
        const text = answerInput.value.trim();
        if (text) parseAnswer(text, true);
    });
    // Yazmaya başlayan kişi konuşmuyordur
    [answerInput, passwordInput].forEach(input => input.addEventListener("input", () => {
        if (session || currentUtterance) {
            stopEverything();
            setStatus("Yazmayı bitirince Devam düğmesine basın");
        }
    }));
}

// =========================================
// ERİŞİLEBİLİRLİK SESLİ AI ASİSTAN (STT + LLM + TTS)
// =========================================
function setupVoiceAssistant() {
    const openVoiceBtn = document.getElementById("btn-voice-assistant");
    const openVoiceLabel = document.getElementById("btn-voice-assistant-label");
    const voiceModal = document.getElementById("voice-assistant-modal");
    const voiceModalContent = document.getElementById("voice-assistant-modal-content");
    const closeVoiceBtn = document.getElementById("btn-close-voice-modal");

    const micBtn = document.getElementById("btn-voice-mic");
    const micIcon = document.getElementById("voice-mic-icon");
    const statusText = document.getElementById("voice-status-text");
    const browserHint = document.getElementById("voice-browser-hint");
    const sampleChips = document.getElementById("voice-sample-chips");
    const transcriptInput = document.getElementById("voice-transcript-input");
    const analyzeBtn = document.getElementById("btn-voice-analyze");

    const followupBox = document.getElementById("voice-followup-box");
    const followupText = document.getElementById("voice-followup-text");
    const answerMicBtn = document.getElementById("btn-voice-answer-mic");

    const draftBox = document.getElementById("voice-draft-box");
    const engineBadge = document.getElementById("voice-engine-badge");
    const replayTtsBtn = document.getElementById("btn-voice-replay-tts");
    const previewTitle = document.getElementById("voice-preview-title");
    const previewCategory = document.getElementById("voice-preview-category");
    const previewLocation = document.getElementById("voice-preview-location");
    const previewExtraWrap = document.getElementById("voice-preview-extra-wrap");
    const previewExtraLabel = document.getElementById("voice-preview-extra-label");
    const previewExtra = document.getElementById("voice-preview-extra");
    const previewDescription = document.getElementById("voice-preview-description");

    const needContactFields = document.getElementById("voice-need-contact-fields");
    const voiceNeedPhone = document.getElementById("voice-need-phone");
    const voiceNeedAddress = document.getElementById("voice-need-address");
    const voicePhoneMicBtn = document.getElementById("btn-voice-phone-mic");
    const voiceAddressMicBtn = document.getElementById("btn-voice-address-mic");
    const contactPrefillNote = document.getElementById("voice-contact-prefill-note");

    const toFormBtn = document.getElementById("btn-voice-to-form");
    const publishBtn = document.getElementById("btn-voice-publish");

    const listingVoiceSwitch = document.getElementById("btn-listing-voice-switch");
    const needVoiceSwitch = document.getElementById("btn-need-voice-switch");

    if (!openVoiceBtn || !voiceModal) return;

    const user = getLoggedInUser();
    if (user && (user.role === "donor" || user.role === "disabled")) {
        openVoiceBtn.style.display = "inline-flex";
        if (openVoiceLabel) {
            openVoiceLabel.textContent = user.role === "disabled" ? "Sesle ihtiyaç ilanı aç" : "Sesle bağış ilanı aç";
        }
    } else {
        openVoiceBtn.style.display = "none";
    }

    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    let activeVoiceSession = null;
    let isListening = false;
    let listeningMode = "command"; // "command" | "confirm" | "need_phone" | "need_address"
    let currentDraft = null;
    let lastConfirmationSpeech = "";

    if (!SpeechRecognition && browserHint) {
        browserHint.textContent = "Tarayıcınız sesli mikrofonu desteklemiyor; metin kutusuna yazarak veya örneklerle devam edebilirsiniz.";
    }

    function stopListeningUI() {
        isListening = false;
        if (micBtn) micBtn.classList.remove("listening");
        if (micIcon) micIcon.className = "fa-solid fa-microphone";
    }

    function renderSampleChips(activeUser) {
        if (!sampleChips || !activeUser) return;
        const samples = activeUser.role === "disabled"
            ? [
                {
                    label: "Tekerlekli Sandalye Talebi",
                    text: "Merhaba, ben Antalya Muratpaşa'dan arıyorum. Babam için manuel bir tekerlekli sandalyeye ihtiyacımız var. Mümkünse katlanabilir olursa arabaya koymamız kolay olur, acil lazım."
                },
                {
                    label: "İşitme Cihazı Pili (Eksik Bilgi)",
                    text: "İşitme cihazı piline ihtiyacım var."
                }
            ]
            : [
                {
                    label: "Tekerlekli Sandalye Bağışı",
                    text: "Elimde az kullanılmış katlanabilir manuel tekerlekli sandalye var, Ankara Çankaya'dayım, bağışlamak istiyorum."
                },
                {
                    label: "Braille Kitap Bağışı",
                    text: "İstanbul Kadıköy'den yazıyorum, sıfır durumda Braille alfabesi eğitim kitap seti bağışlamak istiyorum."
                }
            ];

        sampleChips.innerHTML = "";
        samples.forEach((s) => {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "btn btn--sm";
            btn.textContent = s.label;
            btn.addEventListener("click", () => {
                transcriptInput.value = s.text;
                analyzeTranscript(s.text);
            });
            sampleChips.appendChild(btn);
        });
    }

    function resetVoiceState() {
        currentDraft = null;
        lastConfirmationSpeech = "";
        listeningMode = "command";
        if (transcriptInput) transcriptInput.value = "";
        if (followupBox) followupBox.style.display = "none";
        if (draftBox) draftBox.style.display = "none";
        if (needContactFields) needContactFields.style.display = "none";
        const activeUser = getLoggedInUser();
        if (voiceNeedPhone) voiceNeedPhone.value = (activeUser && activeUser.phone) ? activeUser.phone : "";
        if (voiceNeedAddress) voiceNeedAddress.value = (activeUser && activeUser.address) ? activeUser.address : "";
        if (contactPrefillNote) {
            contactPrefillNote.innerHTML = (activeUser && activeUser.phone && activeUser.address)
                ? "Kayıtlı telefon ve adresiniz dolduruldu, isterseniz değiştirebilirsiniz. Bunlar ilanda görünmez."
                : "Telefon ve adresinizi yazın veya söyleyin. Bunlar ilanda görünmez.";
        }
        if (statusText) statusText.textContent = "Konuşmak için mikrofona dokunun";
        stopListeningUI();
        stopSpeaking();
    }

    function openVoiceModal() {
        const activeUser = getLoggedInUser();
        if (!activeUser || (activeUser.role !== "donor" && activeUser.role !== "disabled")) {
            showToast("Sesli asistanı kullanmak için ihtiyaç sahibi veya bağışçı olarak giriş yapın.", "warning");
            return;
        }
        resetVoiceState();
        renderSampleChips(activeUser);
        const subtitle = document.getElementById("voice-modal-subtitle");
        if (subtitle) {
            subtitle.textContent = activeUser.role === "disabled"
                ? "İhtiyacınız olan cihazı ve bulunduğunuz il/ilçeyi doğal bir şekilde anlatın."
                : "Bağışlamak istediğiniz ürünü, durumunu ve şehrinizi doğal bir şekilde anlatın.";
        }

        voiceModal.style.display = "flex";
        setTimeout(() => {
            voiceModal.style.opacity = "1";
            voiceModal.style.pointerEvents = "auto";
            if (voiceModalContent) voiceModalContent.classList.remove("scale-95", "opacity-0");
        }, 10);
    }

    function closeVoiceModal() {
        if (activeVoiceSession) {
            activeVoiceSession.cancel();
            activeVoiceSession = null;
        }
        stopSpeaking();
        stopListeningUI();
        if (voiceModalContent) voiceModalContent.classList.add("scale-95", "opacity-0");
        voiceModal.style.opacity = "0";
        voiceModal.style.pointerEvents = "none";
        setTimeout(() => {
            voiceModal.style.display = "none";
        }, 300);
    }

    async function analyzeTranscript(rawText) {
        const text = (rawText || "").trim();
        const activeUser = getLoggedInUser();
        if (!activeUser) return;
        if (!text) {
            showToast("Lütfen önce konuşun veya metin girin.", "warning");
            return;
        }

        if (statusText) statusText.textContent = "Yapay zekâ konuşmanızı analiz ediyor...";
        if (analyzeBtn) analyzeBtn.disabled = true;

        const listingType = activeUser.role === "disabled" ? "need" : "donation";

        try {
            const response = await fetch("/api/voice/parse", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRF-Token": getCsrfToken()
                },
                body: JSON.stringify({
                    transcript: text,
                    listing_type: listingType,
                    current_draft: currentDraft
                })
            });

            const data = await response.json();
            if (!response.ok) {
                showToast(data.error || "Sesli komut analiz edilemedi.", "danger");
                if (statusText) statusText.textContent = "Tekrar denemek için mikrofona basın";
                return;
            }

            currentDraft = data.draft;
            lastConfirmationSpeech = data.confirmation_speech || "";

            if (draftBox) draftBox.style.display = "flex";
            if (engineBadge) {
                engineBadge.textContent = data.engine === "evren" ? "EVREN AI ile hazırlandı" : "Yerel çözümleyiciyle hazırlandı";
            }
            if (previewTitle) previewTitle.textContent = data.draft.title || "";
            if (previewCategory) previewCategory.textContent = data.draft.category || "Diğer";
            if (previewLocation) {
                if (data.draft.city && data.draft.district) {
                    previewLocation.textContent = `${data.draft.city} / ${data.draft.district}`;
                } else if (data.draft.city) {
                    previewLocation.textContent = data.draft.city;
                } else {
                    previewLocation.textContent = "Belirtilmedi";
                }
            }
            if (previewDescription) previewDescription.textContent = data.draft.description || "";

            if (previewExtraWrap && previewExtraLabel && previewExtra) {
                const extras = [];
                if (data.draft.sub_type) extras.push(data.draft.sub_type);
                if (data.draft.specs && data.draft.specs.kilo_kg) extras.push(`${data.draft.specs.kilo_kg} kg`);
                if (data.draft.specs && data.draft.specs.pil_numarasi) extras.push(`${data.draft.specs.pil_numarasi} No Pil`);
                if (data.draft.condition) extras.push(data.draft.condition);
                if (data.listing_type === "need" && data.draft.urgency_score >= 8) extras.push("Acil Öncelik");

                if (extras.length > 0) {
                    previewExtraWrap.style.display = "block";
                    previewExtraLabel.textContent = "Detay:";
                    previewExtra.textContent = extras.join(", ");
                } else {
                    previewExtraWrap.style.display = "none";
                }
            }

            if (needContactFields) {
                needContactFields.style.display = listingType === "need" ? "block" : "none";
            }

            if (data.needs_follow_up && data.follow_up_question) {
                listeningMode = "command";
                if (followupBox) followupBox.style.display = "flex";
                if (followupText) followupText.textContent = data.follow_up_question;
                if (statusText) statusText.textContent = "Eksik bilgi bekleniyor — cevabı sesle veya yazarak ekleyin";
                transcriptInput.value = "";
                speakTurkish(data.follow_up_question);
            } else {
                listeningMode = "confirm";
                if (followupBox) followupBox.style.display = "none";
                if (statusText) statusText.textContent = "Taslak hazır! 'Evet, onayla' diyebilir veya düğmeye basabilirsiniz.";
                speakTurkish(lastConfirmationSpeech);
            }
        } catch (err) {
            showToast("Sesli analiz sırasında bağlantı hatası oluştu.", "danger");
            if (statusText) statusText.textContent = "Bağlantı hatası — tekrar deneyin";
        } finally {
            if (analyzeBtn) analyzeBtn.disabled = false;
        }
    }

    async function handleSpokenContact(field, spokenText) {
        try {
            const resp = await fetch("/api/voice/contact-parse", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRF-Token": getCsrfToken()
                },
                body: JSON.stringify({ field, transcript: spokenText })
            });
            const data = await resp.json();
            if (!resp.ok) {
                showToast(data.error || "İletişim bilgisi algılanamadı, lütfen tekrar söyleyin.", "warning");
                speakTurkish(data.error || "Algılayamadım, lütfen tekrar söyleyin.");
                return false;
            }
            if (field === "phone" && voiceNeedPhone) voiceNeedPhone.value = data.value;
            if (field === "address" && voiceNeedAddress) voiceNeedAddress.value = data.value;
            return true;
        } catch (err) {
            showToast("İletişim bilgisi işlenirken bağlantı hatası.", "danger");
            return false;
        }
    }

    function startListening(targetMode = null) {
        if (targetMode) listeningMode = targetMode;

        if (isListening && activeVoiceSession) {
            activeVoiceSession.stop();
            return;
        }

        const session = createTurkishVoiceSession({
            silenceMs: listeningMode === "confirm" ? 2500 : VOICE_SILENCE_MS,
            onInterim: (combined) => {
                if (transcriptInput && (listeningMode === "command" || listeningMode === "confirm")) {
                    transcriptInput.value = combined;
                } else if (listeningMode === "need_phone" && voiceNeedPhone) {
                    voiceNeedPhone.value = combined;
                } else if (listeningMode === "need_address" && voiceNeedAddress) {
                    voiceNeedAddress.value = combined;
                }
            },
            onComplete: async (spoken) => {
                stopListeningUI();
                activeVoiceSession = null;
                if (!spoken) {
                    if (statusText) statusText.textContent = "Ses algılanamadı — tekrar mikrofona dokunun";
                    return;
                }

                if (listeningMode === "need_phone") {
                    const ok = await handleSpokenContact("phone", spoken);
                    if (ok && voiceNeedAddress && !voiceNeedAddress.value.trim()) {
                        listeningMode = "need_address";
                        if (statusText) statusText.textContent = "Telefon alındı. Şimdi tam teslimat adresinizi söyleyin.";
                        speakTurkish("Telefon numaranız kaydedildi. Şimdi tam teslimat adresinizi söyler misiniz?", () => startListening("need_address"));
                    } else if (ok) {
                        listeningMode = "confirm";
                        if (statusText) statusText.textContent = "İletişim bilgileriniz tamam! Şimdi yayınlayabilirsiniz.";
                        speakTurkish("Bilgileriniz tamamlandı. Onaylıyorsanız Evet onayla deyin veya Yayınla düğmesine basın.");
                    }
                    return;
                }

                if (listeningMode === "need_address") {
                    const ok = await handleSpokenContact("address", spoken);
                    if (ok) {
                        listeningMode = "confirm";
                        if (statusText) statusText.textContent = "Adresiniz alındı! Şimdi yayınlayabilirsiniz.";
                        speakTurkish("Teslimat adresiniz kaydedildi. Onaylıyorsanız Evet onayla deyin veya Yayınla düğmesine basın.");
                    }
                    return;
                }

                if (listeningMode === "confirm" && currentDraft) {
                    if (/^(?:evet|onayla|onaylıyorum|yayınla|gönder|tamam)\b/i.test(spoken)) {
                        publishVoiceDraft();
                        return;
                    }
                    if (/^(?:hayır|iptal|vazgeç)\b/i.test(spoken)) {
                        listeningMode = "command";
                        if (statusText) statusText.textContent = "Düzenleme için yeni bilginizi söyleyebilirsiniz";
                        speakTurkish("İlan henüz yayınlanmadı. Eklemek veya değiştirmek istediğiniz bilgiyi söyleyebilirsiniz.");
                        return;
                    }
                }

                analyzeTranscript(spoken);
            },
            onError: (errCode) => {
                stopListeningUI();
                activeVoiceSession = null;
                if (errCode !== "aborted" && errCode !== "no-speech") {
                    showToast("Mikrofon algılamasında sorun oluştu, metin girişini de kullanabilirsiniz.", "warning");
                    if (statusText) statusText.textContent = "Mikrofon durdu — tekrar dokunun veya yazın";
                }
            }
        });

        if (!session) {
            showToast("Bu tarayıcıda Web Speech API desteklenmiyor. Metin alanını kullanabilirsiniz.", "warning");
            return;
        }

        activeVoiceSession = session;
        isListening = true;
        if (micBtn) micBtn.classList.add("listening");
        if (micIcon) micIcon.className = "fa-solid fa-stop";
        if (statusText) {
            if (listeningMode === "need_phone") {
                statusText.textContent = "Telefon numaranızı söyleyin. Bitirince düğmeye basın.";
            } else if (listeningMode === "need_address") {
                statusText.textContent = "Tam teslimat adresinizi söyleyin. Bitirince düğmeye basın.";
            } else if (listeningMode === "confirm") {
                statusText.textContent = "Dinleniyor... 'Evet, onayla' veya ek bilginizi söyleyin";
            } else {
                statusText.textContent = "Dinleniyor. Acele etmeyin, bitirince düğmeye basın.";
            }
        }
        session.start();
    }

    async function publishVoiceDraft() {
        const activeUser = getLoggedInUser();
        if (!activeUser || !currentDraft) return;

        const listingType = activeUser.role === "disabled" ? "need" : "donation";
        const formData = new FormData();
        formData.append("title", currentDraft.title || "Sesli İlan");
        formData.append("category", currentDraft.category || "Diğer");
        formData.append("description", currentDraft.description || currentDraft.title);
        formData.append("listing_type", listingType);
        if (currentDraft.city) formData.append("city", currentDraft.city);
        if (currentDraft.district) formData.append("district", currentDraft.district);

        if (listingType === "need") {
            const phone = (voiceNeedPhone ? voiceNeedPhone.value.trim() : "") || (activeUser.phone || "");
            const address = (voiceNeedAddress ? voiceNeedAddress.value.trim() : "") || (activeUser.address || "");
            if (!phone) {
                showToast("Telefon numaranızı sesle söyleyebilirsiniz.", "warning");
                speakTurkish("Yayınlamak için telefon numaranızı sesli olarak söyler misiniz?", () => startListening("need_phone"));
                return;
            }
            if (!address) {
                showToast("Teslimat adresinizi sesle söyleyebilirsiniz.", "warning");
                speakTurkish("Yayınlamak için tam teslimat adresinizi sesli olarak söyler misiniz?", () => startListening("need_address"));
                return;
            }
            formData.append("contact_phone", phone);
            formData.append("contact_address", address);

            // Kullanıcının yerel önbelleğini de güncel tut
            if (!activeUser.phone || !activeUser.address) {
                activeUser.phone = activeUser.phone || phone;
                activeUser.address = activeUser.address || address;
                localStorage.setItem("user", JSON.stringify(activeUser));
            }
        }

        if (publishBtn) publishBtn.disabled = true;
        showToast("İlanınız yayınlanıyor...", "warning");

        try {
            const response = await fetch("/api/listings", {
                method: "POST",
                headers: { "X-CSRF-Token": getCsrfToken() },
                body: formData
            });
            const data = await response.json();
            if (response.ok) {
                showToast(data.message || "İlanınız başarıyla oluşturuldu.");
                speakTurkish(
                    listingType === "need"
                        ? "İhtiyaç talebiniz oluşturuldu ve yönetici doğrulama sırasına alındı."
                        : "Bağış ilanınız başarıyla yayınlandı."
                );
                closeVoiceModal();
                loadListings();
            } else {
                showToast(data.error || "İlan oluşturulamadı.", "danger");
            }
        } catch (err) {
            showToast("Sunucu ile bağlantı hatası.", "danger");
        } finally {
            if (publishBtn) publishBtn.disabled = false;
        }
    }

    function transferDraftToStandardForm() {
        const activeUser = getLoggedInUser();
        if (!activeUser || !currentDraft) return;
        const draftCopy = { ...currentDraft };
        const phoneCopy = voiceNeedPhone ? voiceNeedPhone.value : "";
        const addressCopy = voiceNeedAddress ? voiceNeedAddress.value : "";
        closeVoiceModal();

        if (activeUser.role === "donor") {
            const titleEl = document.getElementById("listing-title");
            const catEl = document.getElementById("listing-category");
            const descEl = document.getElementById("listing-description");
            const cityEl = document.getElementById("listing-city");
            const distEl = document.getElementById("listing-district");
            if (titleEl) titleEl.value = draftCopy.title || "";
            if (catEl && draftCopy.category) catEl.value = draftCopy.category;
            if (descEl) descEl.value = draftCopy.description || "";
            if (cityEl) cityEl.value = draftCopy.city || "";
            if (distEl) distEl.value = draftCopy.district || "";
            const openListingBtn = document.getElementById("btn-new-listing");
            if (openListingBtn) openListingBtn.click();
        } else {
            const titleEl = document.getElementById("need-title");
            const catEl = document.getElementById("need-category");
            const cityEl = document.getElementById("need-city");
            const distEl = document.getElementById("need-district");
            const phoneEl = document.getElementById("need-phone");
            const addrEl = document.getElementById("need-address");
            const descEl = document.getElementById("need-description");
            if (titleEl) titleEl.value = draftCopy.title || "";
            if (catEl && draftCopy.category) catEl.value = draftCopy.category;
            if (cityEl) cityEl.value = draftCopy.city || "";
            if (distEl) distEl.value = draftCopy.district || "";
            if (phoneEl && phoneCopy) phoneEl.value = phoneCopy;
            if (addrEl && addressCopy) addrEl.value = addressCopy;
            if (descEl) descEl.value = draftCopy.description || "";
            const openNeedBtn = document.getElementById("btn-new-need");
            if (openNeedBtn) openNeedBtn.click();
        }
    }

    openVoiceBtn.addEventListener("click", openVoiceModal);
    if (closeVoiceBtn) closeVoiceBtn.addEventListener("click", closeVoiceModal);
    voiceModal.addEventListener("click", (e) => {
        if (e.target === voiceModal) closeVoiceModal();
    });
    if (micBtn) micBtn.addEventListener("click", () => startListening());
    if (answerMicBtn) answerMicBtn.addEventListener("click", () => startListening("command"));
    if (voicePhoneMicBtn) voicePhoneMicBtn.addEventListener("click", () => {
        speakTurkish("Telefon numaranızı söyleyin.", () => startListening("need_phone"));
    });
    if (voiceAddressMicBtn) voiceAddressMicBtn.addEventListener("click", () => {
        speakTurkish("Tam teslimat adresinizi söyleyin.", () => startListening("need_address"));
    });
    if (analyzeBtn) analyzeBtn.addEventListener("click", () => analyzeTranscript(transcriptInput.value));
    if (replayTtsBtn) replayTtsBtn.addEventListener("click", () => speakTurkish(lastConfirmationSpeech));
    if (publishBtn) publishBtn.addEventListener("click", publishVoiceDraft);
    if (toFormBtn) toFormBtn.addEventListener("click", transferDraftToStandardForm);

    if (listingVoiceSwitch) {
        listingVoiceSwitch.addEventListener("click", () => {
            const closeBtn = document.getElementById("btn-close-modal");
            if (closeBtn) closeBtn.click();
            setTimeout(openVoiceModal, 320);
        });
    }
    if (needVoiceSwitch) {
        needVoiceSwitch.addEventListener("click", () => {
            const closeBtn = document.getElementById("btn-close-need-modal");
            if (closeBtn) closeBtn.click();
            setTimeout(openVoiceModal, 320);
        });
    }
}

// =========================================
// ERİŞİLEBİLİRLİK (A11Y) MODÜLÜ MANTIĞI
// =========================================
document.addEventListener("DOMContentLoaded", () => {
    const a11yToggle = document.getElementById("a11y-toggle");
    const a11yMenu = document.getElementById("a11y-menu");
    const a11yClose = document.getElementById("a11y-close");

    const btnIncrease = document.getElementById("a11y-text-increase");
    const btnDecrease = document.getElementById("a11y-text-decrease");
    const btnContrast = document.getElementById("a11y-contrast");
    const btnTts = document.getElementById("a11y-tts");

    // Yazı boyutu, kontrast gibi sayfalar arasında korunur
    let currentFontSize = Number(localStorage.getItem("fontSize")) || 100;
    if (currentFontSize !== 100) document.documentElement.style.fontSize = currentFontSize + "%";
    let isTtsActive = false;
    let ttsHandler = null;

    if (!a11yToggle) return;

    a11yToggle.addEventListener("click", () => {
        a11yToggle.setAttribute("aria-expanded", String(a11yMenu.classList.toggle("active")));
    });

    a11yClose.addEventListener("click", () => {
        a11yMenu.classList.remove("active");
        a11yToggle.setAttribute("aria-expanded", "false");
        a11yToggle.focus();
    });

    btnIncrease.addEventListener("click", () => {
        if (currentFontSize < 150) {
            currentFontSize += 10;
            document.documentElement.style.fontSize = currentFontSize + "%";
            localStorage.setItem("fontSize", currentFontSize);
        }
    });

    btnDecrease.addEventListener("click", () => {
        if (currentFontSize > 80) {
            currentFontSize -= 10;
            document.documentElement.style.fontSize = currentFontSize + "%";
            localStorage.setItem("fontSize", currentFontSize);
        }
    });

    function setContrast(isActive) {
        document.body.classList.toggle("high-contrast", isActive);
        btnContrast.innerHTML = '<i class="fa-solid fa-circle-half-stroke" aria-hidden="true"></i> Yüksek kontrast '
            + (isActive ? "(açık)" : "(kapalı)");
    }

    btnContrast.addEventListener("click", () => {
        const isActive = !document.body.classList.contains("high-contrast");
        setContrast(isActive);
        localStorage.setItem("highContrast", isActive);
        showToast(isActive ? "Yüksek kontrast açık." : "Yüksek kontrast kapatıldı.");
    });

    if (localStorage.getItem("highContrast") === "true") setContrast(true);

    btnTts.addEventListener("click", () => {
        isTtsActive = !isTtsActive;
        btnTts.innerHTML = isTtsActive ?
            '<i class="fa-solid fa-volume-high" aria-hidden="true"></i> Sesli okuma (açık)' :
            '<i class="fa-solid fa-volume-high" aria-hidden="true"></i> Sesli okuma (kapalı)';

        if (isTtsActive) {
            btnTts.style.backgroundColor = "var(--primary)";
            btnTts.style.color = "white";
            showToast("Sesli okuma açık. Okunmasını istediğiniz metnin üzerine gelin.", "success");

            ttsHandler = (e) => {
                const tagsToRead = ['P', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'SPAN', 'A', 'BUTTON', 'LI', 'TD'];
                if (tagsToRead.includes(e.target.tagName)) {
                    const textToRead = e.target.innerText || e.target.textContent;
                    if (textToRead && textToRead.trim().length > 0) {
                        speakTurkish(textToRead);
                    }
                }
            };
            document.addEventListener('mouseover', ttsHandler);
            document.addEventListener('focusin', ttsHandler);
        } else {
            btnTts.style.backgroundColor = "";
            btnTts.style.color = "";
            stopSpeaking();
            if (ttsHandler) {
                document.removeEventListener('mouseover', ttsHandler);
                document.removeEventListener('focusin', ttsHandler);
            }
            showToast("Sesli okuma kapatıldı.");
        }
    });
});

// ==========================================
// TEK TIKLA DEMO GİRİŞİ (ENABLE_DEMO_LOGIN=true iken)
// ==========================================
async function demoLogin(role) {
    try {
        const response = await fetch('/api/auth/demo', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRF-Token': getCsrfToken()
            },
            body: JSON.stringify({ role: role })
        });

        const data = await response.json();

        if (response.ok) {
            if (data.csrf_token) setCsrfToken(data.csrf_token);
            localStorage.setItem("user", JSON.stringify(data.user));
            showToast(`${data.user.name} olarak giriş yapıldı.`);

            if (role === 'admin') {
                window.location.href = '/admin';
            } else {
                window.location.href = '/';
            }
        } else {
            showToast(data.error || "Demo girişi devre dışı.", "danger");
        }
    } catch (err) {
        console.error("Demo giriş hatası:", err);
        showToast("Bağlantı hatası oluştu.", "danger");
    }
}

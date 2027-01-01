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
    setupHeroSlider();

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
        await loadSuggestion();
        if (!silent) focusLinkedListing();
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
    const itemField = document.getElementById(`${prefix}-item-field`);
    const itemName = document.getElementById(`${prefix}-item-name`);
    const found = document.getElementById(`${prefix}-item-found`);
    let suggested = "";
    // Başlık boşsa veya hâlâ bizim önerimizse eşyanın adıyla doldurulur
    const suggestTitle = (name) => {
        if (title.value.trim() && title.value !== suggested) return;
        suggested = name;
        title.value = name;
    };
    select.addEventListener("change", () => {
        const isOther = select.value === "other";
        renderDeviceQuestions(document.getElementById(`${prefix}-specs`), select.value, side, prefix);
        itemField.hidden = !isOther;
        itemName.required = isOther;
        found.replaceChildren();
        const category = document.getElementById(`${prefix}-category`);
        if (!isOther && select.value) category.value = deviceSchema()[select.value].category;
        suggestTitle(isOther ? itemName.value.trim() : (select.value ? select.selectedOptions[0].textContent.trim() : ""));
        if (isOther && document.activeElement === select) itemName.focus();
    });
    itemName.addEventListener("input", () => suggestTitle(itemName.value.trim()));
    // Yazılan eşya listede varsa seçmesi önerilir; soruları cevaplanan ilan daha iyi eşleşir
    itemName.addEventListener("change", async () => {
        const typed = itemName.value.trim();
        found.replaceChildren();
        if (typed.length < 3) return;
        const data = await askVoiceServer("/api/voice/listing-answer", "typed_item", typed).catch(() => null);
        const label = data && data.value && itemName.value.trim() === typed && deviceSchema()[data.value]?.label;
        if (!label) return;
        const text = document.createElement("p");
        text.textContent = `Listede "${label}" var. Seçerseniz ilanınız daha kolay eşleşir.`;
        const choose = document.createElement("button");
        choose.type = "button";
        choose.className = "btn btn--sm";
        choose.textContent = "Bunu seç";
        choose.addEventListener("click", () => {
            select.value = data.value;
            select.dispatchEvent(new Event("change"));
            select.focus();
        });
        found.replaceChildren(text, choose);
    });
    select.form.addEventListener("reset", () => {
        itemField.hidden = true;
        itemName.required = false;
        found.replaceChildren();
    });
}

// --- İLAN DÜZENLEME: aynı form ilanın bilgileriyle açılır, eşyanın türü değişmez ---
function setEditMode(prefix, listing) {
    const form = document.getElementById(`${prefix}-device`).form;
    const isNeed = prefix === "need";
    form.dataset.listingId = listing ? listing.id : "";
    form.dataset.removeImage = "";
    document.getElementById(isNeed ? "new-need-modal-title" : "new-listing-modal-title").textContent = listing
        ? "İlanı düzenle" : (isNeed ? "İhtiyaç ilanı aç" : "Bağış ilanı aç");
    form.querySelector('[type="submit"]').textContent = listing ? "Kaydet" : (isNeed ? "İlanı gönder" : "İlanı yayınla");
    document.getElementById(`${prefix}-device`).disabled = Boolean(listing);
    document.getElementById(`${prefix}-device-locked`).hidden = !listing;
    document.getElementById(isNeed ? "btn-need-voice-switch" : "btn-listing-voice-switch").hidden = Boolean(listing);
}

function editListing(listingId) {
    const listing = allListings.find(l => l.id === listingId);
    if (!listing) return;
    const isNeed = listing.listing_type === "need";
    const prefix = isNeed ? "need" : "listing";
    const set = (id, value) => { document.getElementById(`${prefix}-${id}`).value = value ?? ""; };
    setEditMode(prefix, listing);
    set("device", listing.device || "other");
    renderDeviceQuestions(document.getElementById(`${prefix}-specs`), listing.device, isNeed ? "need" : "offer", prefix);
    // Taşıma sınırı eski ilanlarda ayrı tutuluyordu
    const specs = { capacity: listing.max_weight_kg, ...listing.spec_values };
    Object.entries(specs).forEach(([key, value]) => {
        const field = document.getElementById(`${prefix}-spec-${key}`);
        if (field) field.value = value ?? "";
    });
    ["title", "description", "city", "district"].forEach(key => set(key, listing[key]));
    const category = document.getElementById(`${prefix}-category`);
    category.value = listing.category;
    if (!category.value) category.value = "Diğer"; // Listede olmayan eski kategori
    if (isNeed) {
        set("phone", listing.contact_phone);
        set("address", listing.contact_address);
    } else if (listing.image_url) {
        document.getElementById("image-preview-img").src = listing.image_url.startsWith("http") ? listing.image_url : `/static/${listing.image_url}`;
        document.getElementById("image-upload-box").classList.add("hidden");
        document.getElementById("image-preview-box").classList.remove("hidden");
        const photoButton = document.getElementById("btn-photo-draft");
        if (photoButton) photoButton.hidden = true; // Yalnızca yeni seçilen fotoğraf okunabilir
    }
    document.getElementById(isNeed ? "btn-new-need" : "btn-new-listing").click();
}

// Yeni ilanı açar veya düzenlenen ilanı kaydeder; başarılıysa sunucunun cevabını döndürür
async function sendListingForm(form, formData) {
    const listingId = Number(form.dataset.listingId);
    if (listingId && form.dataset.removeImage) formData.append("remove_image", "1");
    const button = form.querySelector('[type="submit"]');
    button.disabled = true;
    try {
        const response = await fetch(listingId ? `/api/listings/${listingId}` : "/api/listings", {
            method: listingId ? "PUT" : "POST",
            headers: { "X-CSRF-Token": getCsrfToken() },
            body: formData
        });
        const data = await response.json();
        showToast(data.message || data.error || "İlan kaydedilemedi.", response.ok ? "success" : "danger");
        return response.ok ? data : null;
    } catch (err) {
        showToast("Sunucu ile bağlantı hatası.", "danger");
        return null;
    } finally {
        button.disabled = false;
    }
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
        return `${reason}<p>${waiting}</p>${button(`editListing(${id})`, "Düzenle", "btn--sm")}${button(`deleteListing(${id})`, "İlanı kaldır", "btn--danger btn--sm")}`;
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
    if (!/^listing-\d+$|^suggestion-box$|^verification-banner$/.test(cardId)) return;
    history.replaceState(null, "", window.location.pathname + window.location.search);
    const target = document.getElementById(cardId);
    if (!target || target.style.display === "none") {
        // Bildirimdeki iş bu arada bitmiş olabilir
        if (cardId === "suggestion-box") showToast("Bu öneri artık geçerli değil.", "warning");
        return;
    }
    if (target.tagName === "DETAILS") {
        target.open = true;
        target.querySelector("summary").focus();
        return target.scrollIntoView({ block: "start" });
    }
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
        const schema = deviceSchema();
        const matchedEntry = (draft.device_type && schema[draft.device_type])
            ? [draft.device_type, schema[draft.device_type]]
            : Object.entries(schema).find(([, item]) => item.label.toLocaleLowerCase("tr") === draft.title.toLocaleLowerCase("tr"));
        const select = document.getElementById("listing-device");
        if (matchedEntry && select) {
            if (!select.value) {
                select.value = matchedEntry[0];
                select.dispatchEvent(new Event("change"));
            }
            const deviceField = select.closest(".field");
            if (deviceField) deviceField.hidden = true;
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
            setEditMode("listing", null);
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
        imageInput.addEventListener("change", () => {
            const photoButton = document.getElementById("btn-photo-draft");
            if (photoButton) photoButton.hidden = false;
        });
        removeImgBtn.addEventListener("click", () => {
            form.dataset.removeImage = "1";
            showPhotoDraftStatus("");
            const deviceField = document.getElementById("listing-device")?.closest(".field");
            if (deviceField) deviceField.hidden = false;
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

            const saved = await sendListingForm(e.target, formData);
            if (!saved) return;
            closeModal();
            await loadListings();
            showOwnListing(saved.listing.id);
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
            setEditMode("need", null);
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

            const saved = await sendListingForm(e.target, formData);
            if (!saved) return;
            closeNeedModalFunc();
            await loadListings();
            showOwnListing(saved.listing.id);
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
        .replace(/(\d|kaç)\s*cm\b/g, "$1 santim")
        .replace(/(\d)\s*kg\b/g, "$1 kilo")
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
// SESLE KAYIT (/auth/view) VE ORTAK SORU PENCERESİ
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
    if (has("hayır", "yanlış", "değil", "olmaz", "gerekmez", "istemiyorum", "etmiyorum", "okumadım")) return false;
    return has("evet", "doğru", "tamam", "onay", "kabul", "okudum", "olur") ? true : null;
}

// "Bilmiyorum", "fark etmez" veya "geç" diyen kişinin sorusu boş bırakılır
function spokenSkip(text) {
    const words = text.toLocaleLowerCase("tr-TR").split(/[^\p{L}]+/u).filter(Boolean);
    return words.some(word => /^(bilmiyor|bilmem|geç$|geçelim|atla)/.test(word)) || /fark ?etme[zs]|emin değil/.test(words.join(" "));
}

/**
 * Sırayla soru soran sesli pencere: soruyu okur, cevabı bekler, gerekiyorsa "Doğru mu?" diye sorar, sonrakine geçer.
 * `steps()` o ana kadarki cevaplara göre soruları döndürür. Bir sorunun alanları:
 *   ask, detail (okunur), shown (yalnızca ekranda yazar), decision (evet/hayır), refused, secret, short,
 *   options ([değer, yazı] düğmeleri), typed (seçenekle birlikte yazı da yazılabilir), confirm(değer),
 *   read(metin): { value } veya { message }; undefined dönerse `parse` sunucuya sorar.
 */
function createVoiceWizard({ prefix, modal, content, openBtn, closeBtn, passwordInput = null, steps, parse, onOpen, onRender, onFinish }) {
    const byId = (id) => document.getElementById(id);
    const el = (name) => byId(`${prefix}-${name}`);
    const button = (name) => byId(`btn-${prefix}-${name}`);
    const micBtn = button("mic");
    const answerInput = el("answer");
    const textOf = (value) => (typeof value === "function" ? value() : value) || "";

    let answers = {};
    let currentKey = null;
    let candidate = null;      // Doğru mu diye sorulan cevap
    let firstPassword = null;  // Sesle söylenen parola iki kez aynı duyulmalı
    let misses = 0;
    let session = null;
    let turn = 0;              // Eski konuşma ve isteklerin geç gelen cevabı yok sayılır

    const step = () => steps(answers).find(item => item.key === currentKey);
    const isDecision = () => Boolean(step().decision) || candidate !== null;
    const setStatus = (text) => { el("status-text").textContent = text; };

    function stopEverything() {
        turn += 1;
        if (session) session.cancel();
        session = null;
        stopSpeaking();
        micBtn.classList.remove("listening");
        el("mic-icon").className = "fa-solid fa-microphone";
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

    // Uyarı ekranda da kalır; duymayan veya sesi kapalı olan kişi okuyabilsin
    function warn(text, thenListen = false) {
        el("heard").textContent = text;
        say(text, thenListen);
    }

    function render() {
        const current = step();
        const all = steps(answers);
        const position = all.findIndex(item => item.key === currentKey);
        const note = candidate === null ? textOf(current.detail) || textOf(current.shown) : "";
        const options = candidate === null ? current.options || [] : [];
        el("progress").textContent = `Soru ${position + 1} / ${all.length}`;
        el("question").textContent = candidate !== null ? `${current.confirm(candidate)} Doğru mu?` : textOf(current.ask);
        el("detail").hidden = !note;
        el("detail").textContent = note;
        el("heard").textContent = "";
        el("confirm").hidden = !isDecision();
        el("options").hidden = !options.length;
        el("options").replaceChildren(...options.map(([value, label]) => {
            const choice = document.createElement("button");
            choice.type = "button";
            choice.className = "btn";
            choice.textContent = label;
            choice.addEventListener("click", () => { stopEverything(); choose(value); });
            return choice;
        }));
        el("typed").hidden = isDecision() || (options.length > 0 && !current.typed);
        el("answer-label").textContent = current.secret ? "Klavyeyle yazın (en az 8 karakter)" : "Yazarak cevaplayın";
        answerInput.hidden = Boolean(current.secret);
        answerInput.value = "";
        if (passwordInput) {
            passwordInput.hidden = !current.secret;
            passwordInput.value = "";
        }
        button("back").hidden = position === 0;
        if (onRender) onRender(current);
    }

    function ask(before = "") {
        candidate = null;
        render();
        say([before, textOf(step().ask), textOf(step().detail)].filter(Boolean).join(" "));
    }

    function goTo(key, before = "") {
        currentKey = key;
        misses = 0;
        firstPassword = null;
        // Basılan düğme gizlenirse klavye odağı kaybolmasın
        const hadFocus = el("step").contains(document.activeElement);
        ask(before);
        if (hadFocus && !document.activeElement.offsetParent) el("question").focus();
    }

    function move(direction, before = "") {
        const all = steps(answers);
        const next = all[all.findIndex(item => item.key === currentKey) + direction];
        if (next) goTo(next.key, before);
    }

    function back() {
        if (candidate !== null) ask();
        else move(-1);
    }

    function retry(message) {
        misses += 1;
        // Art arda anlaşılmazsa kişi hazır olana kadar beklenir
        warn(message, misses < 3);
    }

    function listen() {
        const mine = turn;
        const current = step();
        const isShort = isDecision() || (current.options && !current.typed);
        const created = createTurkishVoiceSession({
            silenceMs: isShort ? 1200 : (current.short ? 3500 : VOICE_SILENCE_MS),
            onInterim: (text) => {
                if (mine === turn && !current.secret) el("heard").textContent = text;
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
            setStatus("Bu tarayıcı konuşmayı yazıya çeviremiyor. Yazarak veya düğmelerle cevaplayın.");
            return;
        }
        session = created;
        micBtn.classList.add("listening");
        el("mic-icon").className = "fa-solid fa-stop";
        setStatus(isDecision() ? "Evet veya hayır deyin" : "Dinliyorum, acele etmeyin");
        created.start();
    }

    function handleSpoken(text) {
        const command = text.toLocaleLowerCase("tr-TR").replace(/[^\p{L} ]/gu, "").trim();
        if (/^(geri|geri dön|önceki soru|önceki soruya dön)$/.test(command) && !button("back").hidden) return back();
        if (/^(tekrar|tekrar et|tekrarla|tekrar oku|soruyu tekrarla)$/.test(command)) {
            return candidate !== null ? askIfCorrect(candidate) : ask();
        }
        if (isDecision()) {
            const decision = spokenYesNo(text);
            if (decision === null) return retry("Evet ya da hayır deyin.");
            return decide(decision);
        }
        if (step().secret) return handleSpokenPassword(text);
        handleAnswer(text, false);
    }

    function handleSpokenPassword(text) {
        const digits = spokenDigits(text);
        if (firstPassword === null) {
            if (digits.length < 8) return retry(`${digits.length} rakam duydum. En az 8 rakam söyleyin.`);
            firstPassword = digits;
            misses = 0;
            // Parola yüksek sesle tekrar edilmez; doğruluğu ikinci kez söyletilerek anlaşılır
            el("question").textContent = "Aynı rakamları bir kez daha söyleyin.";
            return say(`${digits.length} rakam aldım. Doğru anladığımdan emin olmak için aynı rakamları bir kez daha söyleyin.`);
        }
        if (digits !== firstPassword) {
            firstPassword = null;
            el("question").textContent = textOf(step().ask);
            return retry("İkisi aynı değildi. Parolanızı baştan söyleyin.");
        }
        answers[currentKey] = digits;
        move(1);
    }

    function askIfCorrect(value) {
        misses = 0;
        candidate = value;
        render();
        say(`${step().confirm(value)} Doğru mu?`);
    }

    // Seçenekli soruda ve boş bırakılan soruda "Doğru mu?" sorulmaz; cevap tekrar edilip devam edilir
    function choose(value) {
        const label = value === "" ? "Tamam, geçiyorum" : (step().options || []).find(option => option[0] === value)?.[1];
        answers[currentKey] = value;
        move(1, label ? `${label}.` : "");
    }

    async function handleAnswer(text, typed) {
        const mine = turn;
        const current = step();
        const local = current.read ? current.read(text) : undefined;
        if (local) {
            if (local.message) return retry(local.message);
            return local.value === "" || !current.confirm ? choose(local.value) : askIfCorrect(local.value);
        }
        setStatus("Cevabınız yazılıyor");
        try {
            const { value, message, error } = await parse(current, text, typed);
            if (mine !== turn) return;
            if (error) return warn(error);
            if (!value) return retry(message);
            askIfCorrect(value);
        } catch (err) {
            if (mine === turn) warn("Bağlantı kurulamadı. Tekrar deneyin.");
        }
    }

    function decide(isYes) {
        misses = 0;
        if (candidate !== null) {
            if (!isYes) return ask("Peki, tekrar soruyorum.");
            answers[currentKey] = candidate;
            candidate = null;
            return move(1);
        }
        const current = step();
        answers[currentKey] = isYes;
        if (!isYes && current.refused) return warn(current.refused);
        if (currentKey !== "finish") return move(1);
        stopEverything();
        onFinish(answers);
    }

    function open() {
        stopEverything();
        answers = {};
        currentKey = null;
        candidate = null;
        if (onOpen) onOpen(answers);
        el("intro").hidden = false;
        el("step").hidden = true;
        modal.style.display = "flex";
        setTimeout(() => {
            modal.style.opacity = "1";
            modal.style.pointerEvents = "auto";
            content.classList.remove("scale-95", "opacity-0");
        }, 10);
    }

    function close() {
        stopEverything();
        answers = {};
        firstPassword = null;
        candidate = null;
        if (passwordInput) passwordInput.value = "";
        content.classList.add("scale-95", "opacity-0");
        modal.style.opacity = "0";
        modal.style.pointerEvents = "none";
        setTimeout(() => { modal.style.display = "none"; }, 300);
    }

    openBtn.addEventListener("click", open);
    closeBtn.addEventListener("click", close);
    modal.addEventListener("click", (e) => { if (e.target === modal) close(); });
    button("start").addEventListener("click", () => {
        el("intro").hidden = true;
        el("step").hidden = false;
        goTo(steps(answers)[0].key);
        el("question").focus();
    });
    micBtn.addEventListener("click", () => {
        if (session) return session.stop();
        // Soru okunurken basılırsa beklemeden dinlemeye geçilir
        stopEverything();
        listen();
    });
    button("yes").addEventListener("click", () => { stopEverything(); decide(true); });
    button("no").addEventListener("click", () => { stopEverything(); decide(false); });
    button("back").addEventListener("click", back);
    el("typed").addEventListener("submit", (e) => {
        e.preventDefault();
        stopEverything();
        if (step().secret) {
            if (passwordInput.value.length < 8) return warn("Parola en az 8 karakter olmalı.");
            answers[currentKey] = passwordInput.value;
            return move(1);
        }
        const text = answerInput.value.trim();
        if (text) handleAnswer(text, true);
    });
    // Yazmaya başlayan kişi konuşmuyordur
    [answerInput, passwordInput].filter(Boolean).forEach(input => input.addEventListener("input", () => {
        if (session || currentUtterance) {
            stopEverything();
            setStatus("Yazmayı bitirince Devam düğmesine basın");
        }
    }));

    return { open, close, goTo, warn, setStatus, answers: () => answers };
}

async function askVoiceServer(path, field, text) {
    const response = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": getCsrfToken() },
        body: JSON.stringify({ field, transcript: text })
    });
    const data = await response.json();
    return response.ok ? data : { error: data.error || "Cevabınız alınamadı. Tekrar deneyin." };
}

const spokenPlace = (value) => value.split("/").reverse().join(", ");

function setupVoiceRegistration() {
    const modal = document.getElementById("voice-register-modal");
    const openBtn = document.getElementById("btn-open-voice-register");
    if (!openBtn || !modal) return;

    const consentText = JSON.parse(document.getElementById("vreg-consent-source").textContent);

    // Her adım tek soru sorar. "confirm" cevabı tekrar eder; "decision" adımında cevabın kendisi evet/hayırdır
    const steps = (answers) => {
        const needsHelp = answers.role === "disabled";
        return [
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
            needsHelp && { key: "place", ask: "Hangi il ve ilçede yaşıyorsunuz?", confirm: value => `${spokenPlace(value)}.` },
            needsHelp && {
                key: "street",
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
            needsHelp && {
                key: "consent", decision: true,
                ask: "Şu metni kabul ediyor musunuz?", detail: consentText,
                refused: "Bu onay olmadan ihtiyaç sahibi hesabı açamıyoruz. Fikriniz değişirse mikrofona basıp evet deyin."
            },
            {
                key: "finish", decision: true,
                ask: "Bütün bilgiler tamam. Hesabınız açılsın mı?",
                refused: "Hesap açılmadı. Bir cevabı değiştirmek için önceki soruya dönün."
            }
        ].filter(Boolean);
    };

    async function submitRegistration(answers) {
        const needsHelp = answers.role === "disabled";
        wizard.setStatus("Hesabınız açılıyor");
        try {
            const response = await fetch("/api/auth/register", {
                method: "POST",
                headers: { "Content-Type": "application/json", "X-CSRF-Token": getCsrfToken() },
                body: JSON.stringify({
                    name: answers.name,
                    role: answers.role,
                    phone: answers.phone,
                    address: needsHelp ? `${answers.street}, ${answers.place}` : "",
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
                return wrong ? wizard.goTo(wrong, message) : wizard.warn(message);
            }
            if (data.csrf_token) setCsrfToken(data.csrf_token);
            localStorage.setItem("user", JSON.stringify(data.user));
            wizard.setStatus("Hesabınız açıldı");
            speakTurkish("Hesabınız açıldı. İlanlar sayfasına geçiyoruz.", () => { window.location.href = "/listings-view"; });
        } catch (err) {
            wizard.setStatus("Bağlantı kurulamadı. Tekrar deneyin.");
        }
    }

    const wizard = createVoiceWizard({
        prefix: "vreg", modal, openBtn, steps,
        content: document.getElementById("voice-register-modal-content"),
        closeBtn: document.getElementById("btn-close-vreg-modal"),
        passwordInput: document.getElementById("vreg-password"),
        parse: async ({ key }, text, typed) => {
            const data = await askVoiceServer("/api/voice/register-parse", key, text);
            // Elle yazılan ad ve adres, tanınmayan bir biçimde olsa da kabul edilir
            if (!data.error && !data.value && typed && ["name", "place", "street"].includes(key)) return { value: text };
            return data;
        },
        onRender: (current) => { document.getElementById("vreg-notice-link").hidden = current.key !== "notice"; },
        onFinish: submitRegistration
    });
}

// =========================================
// SESLE İLAN (/listings-view): eşya, cihaz soruları, durum ve yer sırayla sorulur
// =========================================
const SPOKEN_OPTIONS = {
    manuel: ["manuel", "elle"], akulu: ["akü", "elektrik", "motor"],
    yetiskin: ["yetişkin", "büyük"], cocuk: ["çocuk", "küçük"]
};

// Seçenekli veya sayılı cihaz sorusunun cevabını tarayıcıda anlar
function readDeviceAnswer(field, text) {
    if (spokenSkip(text)) return { value: "" };
    if (!field.options.length) {
        const number = Number(spokenDigits(text));
        return number >= field.min && number <= field.max
            ? { value: String(number) }
            : { message: `${field.min} ile ${field.max} arasında bir sayı söyleyin. Bilmiyorsanız bilmiyorum deyin.` };
    }
    const spoken = text.toLocaleLowerCase("tr-TR");
    let found;
    if (field.key === "folding") {
        const answer = /katlanm/.test(spoken) ? false : spokenYesNo(text) ?? (/katlan/.test(spoken) ? true : null);
        found = answer === null ? [] : [answer ? "evet" : "hayir"];
    } else {
        const digits = spokenDigits(text);
        found = field.options.map(([value]) => value).filter(value => SPOKEN_OPTIONS[value]
            ? SPOKEN_OPTIONS[value].some(stem => spoken.split(/[^\p{L}]+/u).some(word => word.startsWith(stem)))
            : digits === value);
    }
    return found.length === 1
        ? { value: found[0] }
        : { message: `${field.options.map(option => option[1]).join(" veya ")} deyin. Bilmiyorsanız bilmiyorum deyin.` };
}

function setupVoiceAssistant() {
    const modal = document.getElementById("voice-assistant-modal");
    const openBtn = document.getElementById("btn-voice-assistant");
    const user = getLoggedInUser();
    if (!openBtn || !modal) return;
    const canUse = Boolean(user) && ["donor", "disabled"].includes(user.role);
    openBtn.style.display = canUse ? "inline-flex" : "none";
    if (!canUse) return;

    const isNeed = user.role === "disabled";
    document.getElementById("btn-voice-assistant-label").textContent = isNeed ? "Sesle ihtiyaç ilanı aç" : "Sesle bağış ilanı aç";
    const side = isNeed ? "need" : "offer";
    const savedPlace = (user.address || "").match(/([^,/]+)\/\s*([^,/]+)$/);
    const hasContact = Boolean(user.phone && user.address);

    const sentence = (text) => (/[.!?]$/.test(text) ? text : `${text}.`);
    const deviceFields = (item) => (deviceSchema()[item?.device]?.fields || []).filter(f => !(isNeed && f.donor_only));
    const specsOf = (answers) => Object.fromEntries(deviceFields(answers.item)
        .map(f => [f.key, String(answers.item.specs[f.key] ?? answers[`spec_${f.key}`] ?? "")]));

    function placeOf(answers) {
        if (answers.place) return answers.place;
        if (answers.item?.place) return answers.item.place;
        return answers.saved && savedPlace ? `${savedPlace[1].trim()}/${savedPlace[2].trim()}` : "";
    }

    function summary(answers) {
        const specs = specsOf(answers);
        const parts = deviceFields(answers.item).map(f => {
            const value = specs[f.key];
            if (!value) return "";
            if (f.key === "folding") return value === "evet" ? (isNeed ? "katlanır olsun" : "katlanır") : (isNeed ? "" : "katlanmaz");
            if (f.key === "width") return `oturma genişliği ${value} cm`;
            if (f.key === "capacity") return `en fazla ${value} kg taşır`;
            if (f.key === "battery") return `${value} numara`;
            return (f.options.find(option => option[0] === value) || [])[1] || "";
        });
        const place = placeOf(answers);
        return `${[answers.item.title, ...parts].filter(Boolean).join(", ")}.${place ? ` ${spokenPlace(place)}.` : ""}`;
    }

    const describe = (answers) => answers.note
        || (isNeed ? `İhtiyacım olan: ${answers.item.title}.` : `Bağışlamak istediğim: ${answers.item.title}.`);

    function deviceSteps(answers) {
        return deviceFields(answers.item).filter(f => answers.item.specs[f.key] === undefined).map((f, index) => {
            const labels = f.options.map(option => option[1]);
            const choices = ["size", "battery"].includes(f.key) ? ` ${labels.slice(0, -1).join(", ")} veya ${labels.at(-1)}.` : "";
            const canBeAny = isNeed && f.key !== "battery";
            const skipHint = index ? "" : (canBeAny ? " Fark etmezse fark etmez deyin." : " Bilmiyorsanız bilmiyorum deyin.");
            return {
                key: `spec_${f.key}`, typed: !f.options.length, short: true,
                ask: `${f[side]}${choices}${skipHint}`,
                options: [...f.options, ["", canBeAny ? "Fark etmez" : "Bilmiyorum"]],
                read: text => readDeviceAnswer(f, text),
                confirm: f.options.length ? null : value => `${value} ${f.unit}.`
            };
        });
    }

    const steps = (answers) => [
        {
            key: "item",
            ask: isNeed ? "Neye ihtiyacınız var? Örneğin tekerlekli sandalye deyin." : "Ne bağışlamak istiyorsunuz? Örneğin tekerlekli sandalye deyin.",
            confirm: value => `${value.summary}.`
        },
        ...deviceSteps(answers),
        isNeed ? {
            key: "note", typed: true, options: [["", "Hayır, yok"]],
            ask: "Eklemek istediğiniz bir şey var mı? Varsa söyleyin, yoksa hayır deyin.",
            read: text => {
                if (text.trim().split(/\s+/).length > 3) return undefined;
                const answer = spokenYesNo(text);
                if (answer === false || spokenSkip(text) || /^yok\b/i.test(text.trim())) return { value: "" };
                return answer ? { message: "Dinliyorum, söyleyin." } : undefined;
            },
            confirm: sentence
        } : {
            key: "note", ask: "Eşyanın durumu nasıl? Örneğin bir yıl kullanıldı, sağlam çalışıyor deyin.", confirm: sentence
        },
        isNeed && hasContact && {
            key: "saved", decision: true,
            ask: "Eşya, hesabınızdaki telefon ve adresle mi gönderilsin?",
            shown: `${user.phone}, ${user.address}`
        },
        isNeed && !answers.saved && { key: "phone", ask: "Telefon numaranız nedir? İlanda görünmez.", confirm: value => `Numaranız ${value}.` },
        isNeed && !answers.saved && !answers.item?.place && { key: "place", ask: "Hangi il ve ilçede yaşıyorsunuz?", confirm: value => `${spokenPlace(value)}.` },
        isNeed && answers.saved && !answers.item?.place && !savedPlace && { key: "place", ask: "Hangi il ve ilçede yaşıyorsunuz?", confirm: value => `${spokenPlace(value)}.` },
        isNeed && !answers.saved && {
            key: "street", ask: "Mahallenizi, sokağınızı, kapı ve daire numaranızı söyleyin. Adresiniz ilanda görünmez.",
            confirm: value => `Adresiniz ${value}.`
        },
        !isNeed && !answers.item?.place && {
            key: "place", typed: true, options: [["", "Geç"]],
            ask: "Eşya hangi il ve ilçede? Söylemek istemezseniz geç deyin.",
            read: text => (spokenSkip(text) || spokenYesNo(text) === false ? { value: "" } : undefined),
            confirm: value => `${spokenPlace(value)}.`
        },
        {
            key: "finish", decision: true,
            ask: () => `İlanınız hazır. ${summary(answers)} ${isNeed ? "İlan gönderilsin mi?" : "İlan yayınlansın mı?"}`,
            refused: "İlan gönderilmedi. Önceki soruya dönebilir veya Formda düzenle düğmesine basabilirsiniz."
        }
    ].filter(Boolean);

    function contactOf(answers) {
        const saved = answers.saved && hasContact;
        return {
            phone: saved ? user.phone : answers.phone || "",
            address: saved ? user.address : (answers.street ? `${answers.street}, ${placeOf(answers)}` : "")
        };
    }

    async function publish(answers) {
        const formData = new FormData();
        const [district, city] = placeOf(answers).split("/");
        const fields = {
            title: answers.item.title, category: answers.item.category, description: describe(answers),
            listing_type: isNeed ? "need" : "donation",
            device: answers.item.device, specs: JSON.stringify(specsOf(answers)), city, district
        };
        if (isNeed) {
            const contact = contactOf(answers);
            fields.contact_phone = contact.phone;
            fields.contact_address = contact.address;
        }
        Object.entries(fields).forEach(([key, value]) => { if (value) formData.append(key, value); });
        wizard.setStatus("İlanınız gönderiliyor");
        try {
            const response = await fetch("/api/listings", { method: "POST", headers: { "X-CSRF-Token": getCsrfToken() }, body: formData });
            const data = await response.json();
            if (!response.ok) return wizard.warn(data.error || "İlan oluşturulamadı.");
            wizard.close();
            showToast(data.message);
            speakTurkish(data.message);
            await loadListings();
            showOwnListing(data.listing.id);
        } catch (err) {
            wizard.warn("Bağlantı kurulamadı. Tekrar deneyin.");
        }
    }

    // Verilen cevaplar forma aktarılır; bağışçı orada fotoğraf da ekleyebilir
    function moveToForm() {
        const answers = { ...wizard.answers() };
        wizard.close();
        const prefix = isNeed ? "need" : "listing";
        const set = (id, value) => {
            const field = document.getElementById(`${prefix}-${id}`);
            if (field && value) field.value = value;
        };
        if (answers.item) {
            set("device", answers.item.device);
            document.getElementById(`${prefix}-device`).dispatchEvent(new Event("change"));
            Object.entries(specsOf(answers)).forEach(([key, value]) => set(`spec-${key}`, value));
            set("item-name", answers.item.title);
            set("title", answers.item.title);
            set("category", answers.item.category);
            set("description", describe(answers));
            const [district, city] = placeOf(answers).split("/");
            set("city", city);
            set("district", district);
            if (isNeed) {
                set("phone", contactOf(answers).phone);
                set("address", contactOf(answers).address);
            }
        }
        document.getElementById(isNeed ? "btn-new-need" : "btn-new-listing").click();
    }

    const wizard = createVoiceWizard({
        prefix: "vlist", modal, openBtn, steps,
        content: document.getElementById("voice-assistant-modal-content"),
        closeBtn: document.getElementById("btn-close-voice-modal"),
        parse: ({ key }, text) => askVoiceServer("/api/voice/listing-answer", key, text),
        onOpen: () => { document.getElementById("btn-voice-to-form").hidden = true; },
        onRender: () => { document.getElementById("btn-voice-to-form").hidden = !wizard.answers().item; },
        onFinish: publish
    });
    document.getElementById("btn-voice-to-form").addEventListener("click", moveToForm);

    // Açık formdaki "Sesle doldur": form kapanınca sesli pencere açılır
    [["btn-listing-voice-switch", "btn-close-modal"], ["btn-need-voice-switch", "btn-close-need-modal"]].forEach(([switchId, closeId]) => {
        document.getElementById(switchId)?.addEventListener("click", () => {
            document.getElementById(closeId).click();
            setTimeout(wizard.open, 320);
        });
    });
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


// --- ANA SAYFA KAPAK FOTOĞRAF SLAYTI (Erişilebilir, prefers-reduced-motion uyumlu) ---
function setupHeroSlider() {
    const container = document.getElementById("hero-slides");
    if (!container) return;
    const slides = Array.from(container.querySelectorAll(".hero-slide"));
    const dots = Array.from(document.querySelectorAll("[data-hero-slide]"));
    const pauseBtn = document.getElementById("hero-pause");
    if (slides.length < 2) return;

    let current = 0;
    let paused = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let timer = null;

    function showSlide(index) {
        current = (index + slides.length) % slides.length;
        slides.forEach((slide, i) => slide.classList.toggle("is-active", i === current));
        dots.forEach((dot, i) => {
            dot.classList.toggle("is-active", i === current);
            dot.setAttribute("aria-pressed", String(i === current));
        });
    }

    function updatePauseButton() {
        if (!pauseBtn) return;
        pauseBtn.setAttribute("aria-pressed", String(paused));
        pauseBtn.setAttribute("aria-label", paused ? "Fotoğraf geçişini başlat" : "Fotoğraf geçişini duraklat");
        pauseBtn.innerHTML = paused
            ? '<i class="fa-solid fa-play" aria-hidden="true"></i>'
            : '<i class="fa-solid fa-pause" aria-hidden="true"></i>';
    }

    function restartTimer() {
        if (timer) clearInterval(timer);
        if (!paused) {
            timer = setInterval(() => {
                if (document.visibilityState === "visible") showSlide(current + 1);
            }, 4500);
        }
    }

    dots.forEach((dot) => {
        dot.addEventListener("click", () => {
            const idx = Number(dot.getAttribute("data-hero-slide"));
            if (!Number.isNaN(idx)) {
                showSlide(idx);
                restartTimer();
            }
        });
    });

    if (pauseBtn) {
        updatePauseButton();
        pauseBtn.addEventListener("click", () => {
            paused = !paused;
            updatePauseButton();
            restartTimer();
        });
    }

    restartTimer();
}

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
            navLinks.classList.toggle("active");
        });
    }

    await syncServerSession();
    updateAuthUI();

    if (window.location.pathname === "/listings-view") {
        await loadListings();
        setupListingForm();
        setupVerificationForm();
        setupVoiceAssistant();
    }

    if (window.location.pathname.includes("/auth/view") || window.location.pathname.includes("/auth")) {
        setupAuthForms();
        setupVoiceRegistration();
    }
});

// --- TOAST BİLDİRİM SİSTEMİ (XSS Korumalı) ---
function showToast(message, type = "success") {
    const container = document.getElementById("toast-container");
    if (!container) return;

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

    const spanEl = document.createElement("span");
    spanEl.className = "toast-message";
    spanEl.textContent = String(message || "");

    toast.appendChild(iconEl);
    toast.appendChild(spanEl);
    container.appendChild(toast);

    setTimeout(() => {
        toast.style.animation = "slideIn 0.3s ease reverse forwards";
        setTimeout(() => {
            toast.remove();
        }, 300);
    }, 4000);

    toast.addEventListener("click", () => toast.remove());
}

// --- OTURUM YÖNETİMİ ---
function getLoggedInUser() {
    const userStr = localStorage.getItem("user");
    return userStr ? JSON.parse(userStr) : null;
}

function updateAuthUI() {
    const user = getLoggedInUser();
    const authNavItem = document.getElementById("auth-nav-item");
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
                    roleEl.textContent = "YÖNETİCİ";
                } else {
                    roleEl.textContent = user.role === "disabled" ? "İhtiyaç Sahibi" : "Bağışçı";
                }
                roleEl.className = `badge badge-${user.role}`;

                const oldVerified = userInfoContainer.querySelector(".badge-verified");
                if (oldVerified) oldVerified.remove();

                const oldPoints = userInfoContainer.querySelector(".badge-points");
                if (oldPoints) oldPoints.remove();

                if (user.is_verified) {
                    const verifiedBadge = document.createElement("span");
                    verifiedBadge.className = "badge-verified";
                    verifiedBadge.innerHTML = '<i class="fa-solid fa-circle-check"></i> Onaylı';
                    userInfoContainer.appendChild(verifiedBadge);
                }

                if (user.role === 'donor') {
                    const pts = user.goodness_points || 0;
                    let badgeClass = "badge-start";
                    let badgeName = "İyilik Başlangıcı";

                    if (pts >= 150) {
                        badgeClass = "badge-gold";
                        badgeName = "İyilik Meleği";
                    } else if (pts >= 50) {
                        badgeClass = "badge-bronze";
                        badgeName = "Umut Elçisi";
                    }

                    const pointsBadge = document.createElement("span");
                    pointsBadge.className = `badge-points ${badgeClass}`;
                    pointsBadge.innerHTML = `<i class="fa-solid fa-star"></i> ${Number(pts)} Puan - ${escapeHtml(badgeName)}`;
                    userInfoContainer.appendChild(pointsBadge);
                }
            }
            const otherNeedsText = document.getElementById("other-needs-text");
            if (otherNeedsText) {
                otherNeedsText.textContent = user.role === "donor" ? "Umut Bekleyenler" : "Diğer İlanlar";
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

// --- AUTH (GİRİŞ/KAYIT) SAYFASI İŞLEMLERİ ---
function setupAuthForms() {
    const loginTab = document.getElementById("tab-login");
    const registerTab = document.getElementById("tab-register");
    const loginForm = document.getElementById("form-login");
    const registerForm = document.getElementById("form-register");
    const registerRole = document.getElementById("register-role");
    const disabilityGroup = document.getElementById("disability-group");

    if (loginTab && registerTab) {
        loginTab.addEventListener("click", () => {
            loginTab.classList.add("active");
            registerTab.classList.remove("active");
            loginForm.style.display = "block";
            registerForm.style.display = "none";
        });

        registerTab.addEventListener("click", () => {
            registerTab.classList.add("active");
            loginTab.classList.remove("active");
            registerForm.style.display = "block";
            loginForm.style.display = "none";
        });
    }

    if (registerRole && disabilityGroup) {
        registerRole.addEventListener("change", (e) => {
            if (e.target.value === "disabled") {
                disabilityGroup.style.display = "block";
                document.getElementById("register-disability").setAttribute("required", "required");
            } else {
                disabilityGroup.style.display = "none";
                document.getElementById("register-disability").removeAttribute("required");
            }
        });
    }

    if (loginForm) {
        loginForm.addEventListener("submit", async (e) => {
            e.preventDefault();
            const email = document.getElementById("login-email").value;

            try {
                const response = await fetch("/api/auth/login", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRF-Token": getCsrfToken()
                    },
                    body: JSON.stringify({ email })
                });

                const data = await response.json();

                if (response.ok) {
                    if (data.csrf_token) setCsrfToken(data.csrf_token);
                    localStorage.setItem("user", JSON.stringify(data.user));
                    showToast("Giriş başarılı! Yönlendiriliyorsunuz...");
                    updateAuthUI();
                    setTimeout(() => {
                        window.location.href = "/listings-view";
                    }, 1000);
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
            const email = document.getElementById("register-email").value;
            const role = document.getElementById("register-role").value;
            const disability_summary = document.getElementById("register-disability").value;
            const phoneEl = document.getElementById("register-phone");
            const addressEl = document.getElementById("register-address");

            const payload = { name, email, role };
            if (phoneEl && phoneEl.value.trim()) payload.phone = phoneEl.value.trim();
            if (addressEl && addressEl.value.trim()) payload.address = addressEl.value.trim();
            if (role === "disabled") {
                payload.disability_summary = disability_summary;
            }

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
                    showToast("Kayıt başarılı! Giriş yapabilirsiniz.");
                    registerForm.reset();
                    loginTab.click();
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
        grid.innerHTML = '<div style="grid-column: 1/-1; text-align: center; padding: 3rem;"><i class="fa-solid fa-spinner fa-spin fa-2xl" style="color: var(--secondary);"></i><p style="margin-top: 1rem; color: var(--text-muted);">İlanlar yükleniyor...</p></div>';
    }

    try {
        const response = await fetch("/api/listings");
        const freshListings = await response.json();

        if (silent && JSON.stringify(allListings) === JSON.stringify(freshListings)) {
            return;
        }

        allListings = freshListings;
        populateReportListingSelect();
        if (typeof applyFilters === "function") {
            applyFilters();
        } else {
            displayListings(allListings);
        }
    } catch (err) {
        if (!silent) {
            grid.innerHTML = '<div style="grid-column: 1/-1; text-align: center; padding: 3rem; color: var(--danger);"><i class="fa-solid fa-triangle-exclamation fa-2xl"></i><p style="margin-top: 1rem;">İlanlar yüklenirken bir hata oluştu.</p></div>';
        }
    }
}

function getApprovalBadgeMarkup(l) {
    if (l.listing_type !== "need") return "";
    if (l.approval_status === "approved") {
        return '<span class="px-2 py-1 bg-emerald-50 text-emerald-700 rounded-md text-xs font-semibold"><i class="fa-solid fa-circle-check"></i> Onaylı İlan</span>';
    }
    if (l.approval_status === "rejected") {
        return '<span class="px-2 py-1 bg-red-50 text-red-700 rounded-md text-xs font-semibold"><i class="fa-solid fa-circle-xmark"></i> Reddedildi</span>';
    }
    if (l.approval_status === "insufficient_document") {
        return '<span class="px-2 py-1 bg-amber-50 text-amber-800 rounded-md text-xs font-semibold"><i class="fa-solid fa-file-circle-exclamation"></i> Yetersiz Belge</span>';
    }
    return '<span class="px-2 py-1 bg-slate-100 text-slate-700 rounded-md text-xs font-semibold"><i class="fa-solid fa-hourglass-half"></i> İncelemede</span>';
}

function displayListings(listings) {
    const grid = document.getElementById("listings-grid");
    if (!grid) return;

    if (listings.length === 0) {
        grid.innerHTML = '<div style="grid-column: 1/-1; text-align: center; padding: 3rem; color: var(--text-muted);"><i class="fa-solid fa-folder-open fa-2xl"></i><p style="margin-top: 1rem;">Henüz uygun ilan bulunmuyor.</p></div>';
        return;
    }

    const currentUser = getLoggedInUser();

    grid.innerHTML = listings.map(l => {
        let actionBtn = "";

        if (l.status === "open") {
            if (l.listing_type === "donation") {
                if (currentUser && currentUser.role === "disabled") {
                    if (currentUser.is_verified) {
                        actionBtn = `
                        <button onclick="matchListing(${Number(l.id)})" class="flex-1 flex items-center justify-center gap-2 bg-teal-500 hover:bg-teal-600 text-white font-semibold py-2.5 px-2 rounded-xl active:scale-95 transition-transform duration-200 shadow-sm text-sm sm:text-base">
                          <span class="text-lg">🤝</span>
                          <span>İhtiyacım Var (Talep Et)</span>
                        </button>`;
                    } else {
                        actionBtn = '<div class="w-full text-center bg-orange-50 text-orange-700 font-semibold py-2.5 px-4 rounded-xl text-sm border border-orange-200"><i class="fa-solid fa-shield-halved"></i> Talep Etmek İçin Raporunuzu Yükleyip Onay Bekleyin</div>';
                    }
                } else if (currentUser && currentUser.role === "donor") {
                    if (currentUser.id === l.created_by) {
                        actionBtn = `
                        <div class="w-full text-center text-gray-500 font-medium py-2 text-sm mb-2"><i class="fa-solid fa-info-circle"></i> İhtiyaç Sahibinin Talebi Bekleniyor</div>
                        <div class="flex justify-end mt-1">
                            <button onclick="deleteListing(${Number(l.id)})" class="bg-red-50 hover:bg-red-100 text-red-600 font-medium py-1.5 px-3 rounded-lg transition-colors text-xs border border-red-200"><i class="fa-solid fa-trash"></i> Bağış İlanını Kaldır</button>
                        </div>`;
                    } else {
                        actionBtn = '<div class="w-full text-center text-gray-500 font-medium py-2 text-sm"><i class="fa-solid fa-info-circle"></i> İhtiyaç Sahibinin Talebi Bekleniyor</div>';
                    }
                } else {
                    actionBtn = '<a href="/auth/view" class="w-full text-center bg-gray-100 hover:bg-gray-200 text-gray-700 font-semibold py-2.5 px-4 rounded-xl transition-colors duration-200 text-sm"><i class="fa-solid fa-lock"></i> Talep Etmek İçin Giriş Yap</a>';
                }
            } else if (l.listing_type === "need") {
                if (currentUser && currentUser.role === "donor" && l.approval_status === "approved") {
                    actionBtn = `
                    <div class="flex flex-col sm:flex-row gap-2 w-full">
                        <button onclick="matchListing(${Number(l.id)}, 'donate')" class="flex-1 flex items-center justify-center gap-1.5 bg-teal-600 hover:bg-teal-700 text-white font-semibold py-2 px-1 rounded-xl active:scale-95 transition-transform duration-200 shadow-sm text-sm">
                            <span class="text-lg">📦</span>
                            <span>Elindekini Bağışla</span>
                        </button>
                        <button onclick="matchListing(${Number(l.id)}, 'purchase')" class="flex-1 flex items-center justify-center gap-1.5 bg-blue-600 hover:bg-blue-700 text-white font-semibold py-2 px-1 rounded-xl active:scale-95 transition-transform duration-200 shadow-sm text-sm">
                            <span class="text-lg">🛒</span>
                            <span>Üstlen (Satın Al)</span>
                        </button>
                    </div>`;
                } else if (currentUser && currentUser.role === "disabled" && currentUser.id === l.created_by) {
                    const noticeText = l.rejection_reason
                        ? `<div class="w-full text-left bg-amber-50 text-amber-800 border border-amber-200 p-2.5 rounded-lg text-xs mb-2">${escapeHtml(l.rejection_reason)}</div>`
                        : '';
                    actionBtn = `
                    <div class="w-full">
                        ${noticeText}
                        <div class="w-full text-center text-gray-500 font-medium py-1 text-sm mb-2">
                            ${l.approval_status === 'approved' ? '<i class="fa-solid fa-info-circle"></i> Bağışçının Desteği Bekleniyor' : '<i class="fa-solid fa-clock"></i> Yönetici Rapor İncelemesi Bekleniyor'}
                        </div>
                        <div class="flex justify-end mt-1">
                            <button onclick="deleteListing(${Number(l.id)})" class="bg-red-50 hover:bg-red-100 text-red-600 font-medium py-1.5 px-3 rounded-lg transition-colors text-xs border border-red-200"><i class="fa-solid fa-trash"></i> Talebimi Kaldır</button>
                        </div>
                    </div>`;
                } else if (currentUser && currentUser.role === "disabled") {
                    actionBtn = '<div class="w-full text-center text-gray-500 font-medium py-2 text-sm"><i class="fa-solid fa-info-circle"></i> Bağışçının Desteği Bekleniyor</div>';
                } else {
                    actionBtn = '<a href="/auth/view" class="w-full text-center bg-gray-100 hover:bg-gray-200 text-gray-700 font-semibold py-2.5 px-4 rounded-xl transition-colors duration-200 text-sm"><i class="fa-solid fa-lock"></i> Destek Olmak İçin Giriş Yap</a>';
                }
            }
        } else if (l.status === "closed") {
            const safeDonorName = escapeHtml(l.matched_donor_name || "Bir Üye");
            actionBtn = `<div class="w-full text-center bg-slate-100 text-slate-700 border border-slate-200 font-semibold py-2.5 px-3 rounded-xl text-sm"><i class="fa-solid fa-award text-emerald-600 mr-1"></i> Dayanışma Tamamlandı (${safeDonorName})</div>`;
        } else {
            const safeDonorName = escapeHtml(l.matched_donor_name || "Bir Üye");
            if (l.listing_type === "donation") {
                const isCreator = currentUser && currentUser.id === l.created_by;
                const isMatchedUser = currentUser && currentUser.id === l.matched_donor_id;
                if (isCreator && l.claimer_name) {
                    actionBtn = `
                    <div class="flex-1 w-full">
                        <div class="w-full bg-teal-50 p-4 rounded-xl border border-teal-200 mt-2 mb-2">
                            <div class="text-sm font-bold text-teal-800 mb-2 border-b border-teal-200 pb-1"><i class="fa-solid fa-address-book"></i> Talep Edenin İletişim Bilgileri</div>
                            <p class="text-xs text-teal-900 mb-1"><strong><i class="fa-solid fa-user text-teal-600 w-4"></i></strong> ${escapeHtml(l.claimer_name)}</p>
                            <p class="text-xs text-teal-900 mb-1"><strong><i class="fa-solid fa-phone text-teal-600 w-4"></i></strong> ${escapeHtml(l.claimer_phone)}</p>
                            <p class="text-xs text-teal-900"><strong><i class="fa-solid fa-map-location-dot text-teal-600 w-4"></i></strong> ${escapeHtml(l.claimer_address)}</p>
                        </div>
                        <div class="flex justify-end mt-1">
                            <button onclick="closeListing(${Number(l.id)})" class="bg-emerald-600 hover:bg-emerald-700 text-white font-medium py-1.5 px-3 rounded-lg transition-colors text-xs"><i class="fa-solid fa-check-double"></i> Teslim Edildi</button>
                        </div>
                    </div>`;
                } else if (isMatchedUser) {
                    actionBtn = `
                    <div class="w-full">
                        <div class="w-full text-center bg-emerald-50 text-emerald-600 border border-emerald-200 font-medium py-2 rounded-xl text-sm mb-2"><i class="fa-solid fa-circle-check"></i> Bu ilanı siz talep ettiniz.</div>
                        <div class="flex justify-between gap-2 mt-1">
                            <button onclick="closeListing(${Number(l.id)})" class="bg-emerald-600 hover:bg-emerald-700 text-white font-medium py-1.5 px-3 rounded-lg transition-colors text-xs"><i class="fa-solid fa-check-double"></i> Teslim Aldım</button>
                            <button onclick="cancelMatch(${Number(l.id)})" class="bg-red-50 hover:bg-red-100 text-red-600 font-medium py-1.5 px-3 rounded-lg transition-colors text-xs border border-red-200"><i class="fa-solid fa-xmark"></i> Talebimi İptal Et</button>
                        </div>
                    </div>`;
                } else {
                    actionBtn = `<div class="w-full text-center bg-emerald-50 text-emerald-600 border border-emerald-200 font-medium py-2 rounded-xl text-sm"><i class="fa-solid fa-circle-check"></i> ${safeDonorName} isimli üyeye rezerve edildi</div>`;
                }
            } else {
                const isCreator = currentUser && currentUser.id === l.created_by;
                const isMatchedDonor = currentUser && currentUser.id === l.matched_donor_id;
                if (isMatchedDonor) {
                    actionBtn = `
                    <div class="w-full">
                    ${l.contact_phone ? `
                    <div class="flex-1 w-full bg-blue-50 p-4 rounded-xl border border-blue-200 mt-2 mb-2">
                        <div class="text-sm font-bold text-blue-800 mb-2 border-b border-blue-200 pb-1"><i class="fa-solid fa-address-book"></i> İhtiyaç Sahibinin İletişim Bilgileri</div>
                        <p class="text-xs text-blue-900 mb-1"><strong><i class="fa-solid fa-user text-blue-600 w-4"></i></strong> ${escapeHtml(l.creator_name)}</p>
                        <p class="text-xs text-blue-900 mb-1"><strong><i class="fa-solid fa-phone text-blue-600 w-4"></i></strong> ${escapeHtml(l.contact_phone)}</p>
                        <p class="text-xs text-blue-900"><strong><i class="fa-solid fa-map-location-dot text-blue-600 w-4"></i></strong> ${escapeHtml(l.contact_address)}</p>
                    </div>` : '<div class="w-full text-center bg-blue-50 text-blue-600 border border-blue-200 font-medium py-2 rounded-xl text-sm mb-2"><i class="fa-solid fa-circle-check"></i> Bu ihtiyacı siz üstlendiniz.</div>'}
                    <div class="flex justify-between gap-2 mt-1">
                        <button onclick="closeListing(${Number(l.id)})" class="bg-emerald-600 hover:bg-emerald-700 text-white font-medium py-1.5 px-3 rounded-lg transition-colors text-xs"><i class="fa-solid fa-check-double"></i> Teslim Edildi</button>
                        <button onclick="cancelMatch(${Number(l.id)})" class="bg-red-50 hover:bg-red-100 text-red-600 font-medium py-1.5 px-3 rounded-lg transition-colors text-xs border border-red-200"><i class="fa-solid fa-xmark"></i> İşlemi İptal Et</button>
                    </div>
                    </div>`;
                } else if (isCreator) {
                    actionBtn = `
                    <div class="w-full">
                        <div class="w-full text-center bg-emerald-50 text-emerald-700 border border-emerald-200 font-medium py-2 rounded-xl text-sm mb-2"><i class="fa-solid fa-hand-holding-heart"></i> Talebiniz ${safeDonorName} tarafından üstlenildi</div>
                        <div class="flex justify-end mt-1">
                            <button onclick="closeListing(${Number(l.id)})" class="bg-emerald-600 hover:bg-emerald-700 text-white font-medium py-1.5 px-3 rounded-lg transition-colors text-xs"><i class="fa-solid fa-check-double"></i> Teslim Aldım</button>
                        </div>
                    </div>`;
                } else {
                    actionBtn = `<div class="w-full text-center bg-emerald-50 text-emerald-600 border border-emerald-200 font-medium py-2 rounded-xl text-sm"><i class="fa-solid fa-hand-holding-heart"></i> Bu ihtiyaç ${safeDonorName} tarafından karşılandı</div>`;
                }
            }
        }

        let verifiedBadgeMarkup = "";
        if (l.creator_is_verified) {
            let details = "";
            if (l.creator_percentage && l.creator_group) {
                details = ` (%${escapeHtml(l.creator_percentage)} ${escapeHtml(l.creator_group)})`;
            }
            verifiedBadgeMarkup = `
            <div class="flex items-center gap-1 text-emerald-600 bg-emerald-50 px-2 py-1 rounded-md text-xs font-medium" title="Manuel İnceleme Onaylı">
              <i class="fa-solid fa-circle-check"></i>
              <span>Onaylı${details}</span>
            </div>`;
        }

        let imageMarkup = '<div class="h-48 bg-gray-100 flex items-center justify-center text-gray-400"><i class="fa-solid fa-image text-4xl opacity-50"></i></div>';
        if (l.image_url) {
            const safeUrl = escapeHtml(l.image_url.startsWith('http') ? l.image_url : `/static/${l.image_url}`);
            imageMarkup = `<img src="${safeUrl}" alt="İlan Görseli" class="w-full h-48 object-cover border-b border-gray-100">`;
        }

        const cardBorderColor = l.listing_type === 'need' ? 'border-orange-200' : 'border-gray-100';
        const badgeType = l.listing_type === 'need'
            ? `<span class="px-3 py-1 bg-orange-100 text-orange-700 text-xs font-bold rounded-full uppercase tracking-wider"><i class="fa-solid fa-bullhorn mr-1"></i> İHTİYAÇ: ${escapeHtml(l.category)}</span>`
            : `<span class="px-3 py-1 bg-indigo-50 text-indigo-600 text-xs font-bold rounded-full uppercase tracking-wider"><i class="fa-solid fa-gift mr-1"></i> BAĞIŞ: ${escapeHtml(l.category)}</span>`;

        let locationMarkup = "";
        if (l.city && l.district) {
            const locColor = l.listing_type === 'need' ? 'text-orange-600' : 'text-indigo-600';
            locationMarkup = `<div class="text-xs ${locColor} mt-2 flex items-center gap-1 font-medium"><i class="fa-solid fa-location-dot"></i> ${escapeHtml(l.city)} / ${escapeHtml(l.district)}</div>`;
        } else if (l.city) {
            const locColor = l.listing_type === 'need' ? 'text-orange-600' : 'text-indigo-600';
            locationMarkup = `<div class="text-xs ${locColor} mt-2 flex items-center gap-1 font-medium"><i class="fa-solid fa-location-dot"></i> ${escapeHtml(l.city)}</div>`;
        }

        return `
            <div class="bg-white rounded-2xl shadow-sm hover:shadow-md transition-shadow duration-300 border ${cardBorderColor} overflow-hidden flex flex-col h-full text-left">
              ${imageMarkup}
              <div class="p-5 flex-1 flex flex-col">
                <div class="flex items-center justify-between gap-2 flex-wrap mb-3">
                  ${badgeType}
                  ${verifiedBadgeMarkup}
                  ${getApprovalBadgeMarkup(l)}
                </div>
                <h3 class="text-xl font-bold text-gray-900 mb-2 line-clamp-2">
                  ${escapeHtml(l.title)}
                </h3>
                <p class="text-gray-600 text-sm line-clamp-3 mb-4 flex-1">
                  ${escapeHtml(l.description)}
                </p>
                <div class="text-xs text-gray-500 mt-2 flex items-center justify-between">
                  <div class="flex items-center gap-1">
                    <i class="fa-solid fa-user"></i> <strong>${escapeHtml(l.creator_name)}</strong>
                  </div>
                  ${locationMarkup}
                </div>
              </div>
              <div class="p-4 pt-0 mt-auto flex gap-3 w-full">
                ${actionBtn}
              </div>
            </div>
        `;
    }).join("");
}

let currentMainFilter = 'all';

function setMainFilter(filterType) {
    currentMainFilter = filterType;

    const buttons = document.querySelectorAll(".main-filter-btn");
    buttons.forEach(b => {
        if (b.getAttribute("data-filter") === filterType) {
            b.classList.add("ring-4", "shadow-md");
            if (filterType === 'my-listings') b.classList.add("border-blue-500");
            else if (filterType === 'other-needs') b.classList.add("border-orange-500");
            else if (filterType === 'donations') b.classList.add("border-teal-500");
            b.classList.remove("border-gray-200");
        } else {
            b.classList.remove("ring-4", "shadow-md", "border-blue-500", "border-orange-500", "border-teal-500");
            b.classList.add("border-gray-200");
        }
    });

    applyFilters();
}

function applyFilters() {
    let filtered = allListings;
    const currentUser = getLoggedInUser();

    if (currentMainFilter === 'my-listings') {
        if (!currentUser) {
            filtered = [];
        } else {
            filtered = allListings.filter(l => {
                if (l.created_by === currentUser.id) return true;
                if (currentUser.role === 'donor' && l.matched_donor_id === currentUser.id) return true;
                return false;
            });
        }
    } else if (currentMainFilter === 'other-needs') {
        filtered = allListings.filter(l => l.listing_type === 'need');
        if (currentUser) {
            filtered = filtered.filter(l => l.created_by !== currentUser.id);
        }
    } else if (currentMainFilter === 'donations') {
        filtered = allListings.filter(l => l.listing_type === 'donation');
        if (currentUser) {
            filtered = filtered.filter(l => l.created_by !== currentUser.id);
        }
    }

    const searchInput = document.getElementById("search-input");
    const query = searchInput ? searchInput.value.toLowerCase() : "";
    if (query) {
        filtered = filtered.filter(l =>
            l.title.toLowerCase().includes(query) ||
            (l.description && l.description.toLowerCase().includes(query)) ||
            (l.category && l.category.toLowerCase().includes(query)) ||
            (l.creator_name && l.creator_name.toLowerCase().includes(query))
        );
    }

    displayListings(filtered);
}

function filterBySearch() {
    applyFilters();
}

async function matchListing(listingId, actionType = 'default') {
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

            claimModalBackdrop.style.display = "flex";
            setTimeout(() => {
                claimModalBackdrop.style.opacity = "1";
                claimModalBackdrop.style.pointerEvents = "auto";
                const content = document.getElementById("claim-modal-content");
                if (content) content.classList.remove("scale-95", "opacity-0");
            }, 10);
        }
        return;
    } else if (listing.listing_type === "need") {
        if (!user || user.role !== "donor") {
            showToast("İhtiyaç ilanlarına destek olabilmek için bağışçı girişi yapmanız gerekmektedir.", "danger");
            return;
        }

        let newTab = null;
        if (actionType === 'purchase') {
            newTab = window.open("about:blank", "_blank");
        }

        submitMatchRequest(listingId, {}, actionType === 'purchase', newTab);
    }
}

async function submitMatchRequest(listingId, payload, isNeedMatch = false, newTab = null) {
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
            loadListings();

            if (data.cargo_code) {
                alert(`EŞLEŞME BAŞARILI!\n\nDemo Lojistik Kargo Kodu: ${data.cargo_code}\nUmut Bağı'na desteğiniz için teşekkürler!`);
            }

            if (isNeedMatch && newTab) {
                const searchQuery = encodeURIComponent((data.listing && data.listing.title) || "engelli destek ekipmanı");
                newTab.location.href = `https://www.google.com/search?tbm=shop&q=${searchQuery}`;
            }
        } else {
            if (newTab) newTab.close();
            showToast(data.error || "Eşleşme başarısız oldu.", "danger");
        }
    } catch (err) {
        if (newTab) newTab.close();
        showToast("Sunucu ile bağlantı hatası.", "danger");
    }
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
    if (!confirm("Teslimatın tamamlandığını ve dayanışmanın başarıyla sonuçlandığını onaylıyor musunuz?")) return;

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
            if (removeImgBtn) removeImgBtn.click();
        }, 300);
    };

    if (openModalBtn && modalBackdrop) openModalBtn.addEventListener("click", openModal);
    if (closeModalBtn && modalBackdrop) closeModalBtn.addEventListener("click", closeModal);
    if (cancelModalBtn && modalBackdrop) cancelModalBtn.addEventListener("click", closeModal);

    if (modalBackdrop) {
        modalBackdrop.addEventListener("click", (e) => {
            if (e.target === modalBackdrop) closeModal();
        });
    }

    if (imageInput && uploadBox && previewBox && previewImg && removeImgBtn) {
        imageInput.addEventListener("change", (e) => {
            const file = e.target.files[0];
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
            uploadBox.classList.add("border-blue-500", "bg-blue-50");
        });

        uploadBox.addEventListener("dragleave", () => {
            uploadBox.classList.remove("border-blue-500", "bg-blue-50");
        });

        uploadBox.addEventListener("drop", (e) => {
            e.preventDefault();
            uploadBox.classList.remove("border-blue-500", "bg-blue-50");
            const file = e.dataTransfer.files[0];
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

        removeImgBtn.addEventListener("click", () => {
            imageInput.value = "";
            previewImg.src = "";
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
                    showToast("Bağış ilanınız başarıyla oluşturuldu.");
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
            const title = (titleEl && titleEl.value.trim()) ? titleEl.value.trim() : `${activeUser.name} kullanıcısının İhtiyacı`;

            const formData = new FormData();
            formData.append("title", title);
            formData.append("category", category);
            formData.append("description", description);
            formData.append("listing_type", "need");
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

function populateReportListingSelect() {
    const select = document.getElementById("report-listing-select");
    const user = getLoggedInUser();
    if (!select || !user) return;

    const currentValue = select.value;
    select.innerHTML = '<option value="">Genel Üyelik Doğrulaması</option>';

    allListings
        .filter(l => l.listing_type === "need" && l.created_by === user.id)
        .forEach(l => {
            const opt = document.createElement("option");
            opt.value = String(l.id);
            opt.textContent = `#${l.id} - ${l.title} (${l.approval_status})`;
            select.appendChild(opt);
        });

    if (currentValue) select.value = currentValue;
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
            pending: "İncelemede (Manuel Kontrol Bekliyor)",
            verified: "Onaylandı",
            unverified: "Reddedildi",
            insufficient_document: "Yetersiz Belge"
        };
        listEl.innerHTML = reports.map(r => `
            <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 0.5rem; padding: 0.65rem 0.9rem; font-size: 0.85rem; color: #334155;">
                <strong>Başvuru #${Number(r.id)}</strong>${r.listing_id ? ` (İlan #${Number(r.listing_id)})` : ''} —
                <span>${escapeHtml(statusMap[r.status] || r.status)}</span>
                <div style="color: #475569; margin-top: 0.25rem;">${escapeHtml(r.user_notice)}</div>
            </div>
        `).join("");
    } catch (err) {
        // Sessiz geç
    }
}

// --- KVKK UYUMLU ŞİFRELİ PDF RAPOR YÜKLEME KONTROLLERİ ---
async function setupVerificationForm() {
    const banner = document.getElementById("verification-banner");
    const form = document.getElementById("form-verify-report");
    const fileInput = document.getElementById("report-file");
    const fileNameSpan = document.getElementById("selected-file-name");
    const consentCheckbox = document.getElementById("report-consent-checkbox");
    const consentTextEl = document.getElementById("kvkk-consent-text");

    const user = getLoggedInUser();

    if (banner) {
        banner.style.display = (user && user.role === "disabled") ? "flex" : "none";
    }

    if (!user || user.role !== "disabled") return;

    if (consentTextEl) {
        try {
            const consentRes = await fetch("/api/reports/consent-text");
            if (consentRes.ok) {
                const consentData = await consentRes.json();
                consentTextEl.textContent = consentData.text || "";
            }
        } catch (err) {
            consentTextEl.textContent = "Raporunuz yalnızca yönetici incelemesi amacıyla şifreli olarak saklanır.";
        }
    }

    populateReportListingSelect();
    loadMyReports();

    if (fileInput && fileNameSpan) {
        fileInput.addEventListener("change", (e) => {
            if (e.target.files.length > 0) {
                fileNameSpan.textContent = e.target.files[0].name;
            } else {
                fileNameSpan.textContent = "Dosya seçilmedi";
            }
        });
    }

    if (form) {
        form.addEventListener("submit", async (e) => {
            e.preventDefault();

            const activeUser = getLoggedInUser();
            if (!activeUser) {
                showToast("Lütfen önce giriş yapın.", "danger");
                return;
            }

            if (!consentCheckbox || !consentCheckbox.checked) {
                showToast("KVKK açık rıza onay kutusu işaretlenmeden rapor yüklenemez.", "danger");
                return;
            }

            if (fileInput.files.length === 0) {
                showToast("Lütfen doğrulanacak PDF raporunuzu seçin.", "danger");
                return;
            }

            const selectedListingId = document.getElementById("report-listing-select")?.value || "";
            const formData = new FormData();
            formData.append("report", fileInput.files[0]);
            formData.append("consent_accepted", "true");
            if (selectedListingId) {
                formData.append("listing_id", selectedListingId);
            }

            showToast("Rapor şifrelenerek inceleme kuyruğuna gönderiliyor...", "warning");

            try {
                const response = await fetch("/api/reports/upload", {
                    method: "POST",
                    headers: { "X-CSRF-Token": getCsrfToken() },
                    body: formData
                });

                const data = await response.json();

                if (response.ok) {
                    showToast(data.message || "Raporunuz incelemeye alındı.");
                    form.reset();
                    if (fileNameSpan) fileNameSpan.textContent = "Dosya seçilmedi";
                    loadMyReports();
                    loadListings();
                } else {
                    showToast(data.error || "Rapor yüklenemedi. Lütfen geçerli bir PDF yükleyin.", "danger");
                }
            } catch (err) {
                showToast("Rapor yükleme servisine bağlanılamadı.", "danger");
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

        const isAnyModalOpen =
            (claimModal && claimModal.style.display !== "none") ||
            (newNeedModal && newNeedModal.style.display !== "none") ||
            (newDonationModal && newDonationModal.style.display !== "none") ||
            (voiceModal && voiceModal.style.display !== "none");

        if (!isAnyModalOpen) {
            loadListings(true);
        }
    }, 5000);
});

// =========================================
// ORTAK TÜRKÇE SES YARDIMCILARI (CONTINUOUS STT + TTS)
// =========================================
function speakTurkish(text, onDone = null) {
    if (!text) {
        if (onDone) onDone();
        return;
    }
    if ("speechSynthesis" in window) {
        window.speechSynthesis.cancel();
        const utterance = new SpeechSynthesisUtterance(text);
        utterance.lang = "tr-TR";
        utterance.rate = 1.0;
        if (onDone) {
            utterance.onend = () => onDone();
            utterance.onerror = () => onDone();
        }
        window.speechSynthesis.speak(utterance);
    } else if (onDone) {
        onDone();
    }
}

function createTurkishVoiceSession({ onInterim, onComplete, onError }) {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) return null;

    const recognition = new SpeechRecognition();
    recognition.lang = "tr-TR";
    recognition.interimResults = true;
    recognition.continuous = true;

    let committedFinal = "";
    let latestInterim = "";
    let stoppedManually = false;
    let silenceTimer = null;
    let initialTimer = null;

    const clearTimers = () => {
        if (silenceTimer) { clearTimeout(silenceTimer); silenceTimer = null; }
        if (initialTimer) { clearTimeout(initialTimer); initialTimer = null; }
    };

    const scheduleSilenceStop = () => {
        if (silenceTimer) clearTimeout(silenceTimer);
        if (initialTimer) { clearTimeout(initialTimer); initialTimer = null; }
        silenceTimer = setTimeout(() => {
            try { recognition.stop(); } catch (_) {}
        }, 2600);
    };

    // Konuşma başlamazsa 8 saniye sonra kapat
    initialTimer = setTimeout(() => {
        if (!committedFinal.trim() && !latestInterim.trim()) {
            try { recognition.stop(); } catch (_) {}
        }
    }, 8000);

    recognition.onresult = (event) => {
        let newFinal = "";
        let interim = "";
        for (let i = event.resultIndex; i < event.results.length; i++) {
            const piece = event.results[i][0].transcript;
            if (event.results[i].isFinal) {
                newFinal += piece + " ";
            } else {
                interim += piece;
            }
        }
        if (newFinal) {
            committedFinal = (committedFinal + " " + newFinal).trim();
        }
        latestInterim = interim.trim();
        const combined = (committedFinal + (latestInterim ? " " + latestInterim : "")).trim();
        if (combined) {
            scheduleSilenceStop();
        }
        if (onInterim) onInterim(combined);
    };

    recognition.onerror = (event) => {
        clearTimers();
        if (onError) onError(event.error);
    };

    recognition.onend = () => {
        clearTimers();
        const combined = (committedFinal + (latestInterim ? " " + latestInterim : "")).trim();
        if (onComplete) onComplete(combined, stoppedManually);
    };

    return {
        start: () => {
            if ("speechSynthesis" in window) window.speechSynthesis.cancel();
            setTimeout(() => {
                try {
                    recognition.start();
                } catch (err) {
                    clearTimers();
                    if (onError) onError("start_failed");
                }
            }, 140);
        },
        stop: () => {
            stoppedManually = true;
            clearTimers();
            try { recognition.stop(); } catch (_) {}
        }
    };
}

// =========================================
// SESLİ KAYIT ASİSTANI (/auth/view)
// =========================================
function setupVoiceRegistration() {
    const openBtn = document.getElementById("btn-open-voice-register");
    const modal = document.getElementById("voice-register-modal");
    const modalContent = document.getElementById("voice-register-modal-content");
    const closeBtn = document.getElementById("btn-close-vreg-modal");
    const micBtn = document.getElementById("btn-vreg-mic");
    const micIcon = document.getElementById("vreg-mic-icon");
    const statusText = document.getElementById("vreg-status-text");
    const sampleBtn = document.getElementById("btn-vreg-sample");
    const transcriptInput = document.getElementById("vreg-transcript-input");
    const analyzeBtn = document.getElementById("btn-vreg-analyze");
    const followupBox = document.getElementById("vreg-followup-box");
    const followupText = document.getElementById("vreg-followup-text");
    const answerMicBtn = document.getElementById("btn-vreg-answer-mic");
    const draftBox = document.getElementById("vreg-draft-box");
    const replayBtn = document.getElementById("btn-vreg-replay-tts");
    const submitBtn = document.getElementById("btn-vreg-submit");

    if (!openBtn || !modal) return;

    let activeSession = null;
    let isListening = false;
    let listeningMode = "command";
    let regDraft = null;
    let lastSpeech = "";

    function stopUI() {
        isListening = false;
        activeSession = null;
        if (micBtn) micBtn.classList.remove("listening");
        if (micIcon) micIcon.className = "fa-solid fa-microphone";
    }

    function openModal() {
        regDraft = null;
        lastSpeech = "";
        listeningMode = "command";
        if (transcriptInput) transcriptInput.value = "";
        if (followupBox) followupBox.style.display = "none";
        if (draftBox) draftBox.style.display = "none";
        if (statusText) statusText.textContent = "Kayıt için mikrofona dokunun ve konuşun";
        stopUI();
        modal.style.display = "flex";
        setTimeout(() => {
            modal.style.opacity = "1";
            modal.style.pointerEvents = "auto";
            if (modalContent) modalContent.classList.remove("scale-95", "opacity-0");
        }, 10);
    }

    function closeModal() {
        if (activeSession) activeSession.stop();
        if ("speechSynthesis" in window) window.speechSynthesis.cancel();
        stopUI();
        if (modalContent) modalContent.classList.add("scale-95", "opacity-0");
        modal.style.opacity = "0";
        modal.style.pointerEvents = "none";
        setTimeout(() => { modal.style.display = "none"; }, 300);
    }

    async function analyzeReg(rawText) {
        const text = (rawText || "").trim();
        if (!text) {
            showToast("Lütfen önce konuşun veya bilgilerinizi yazın.", "warning");
            return;
        }
        if (statusText) statusText.textContent = "Kayıt bilgileriniz analiz ediliyor...";
        if (analyzeBtn) analyzeBtn.disabled = true;

        try {
            const resp = await fetch("/api/voice/register-parse", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRF-Token": getCsrfToken()
                },
                body: JSON.stringify({ transcript: text, current_draft: regDraft })
            });
            const data = await resp.json();
            if (!resp.ok) {
                showToast(data.error || "Kayıt bilgisi analiz edilemedi.", "danger");
                return;
            }
            regDraft = data.draft;
            lastSpeech = data.confirmation_speech || "";

            if (draftBox) draftBox.style.display = "flex";
            document.getElementById("vreg-preview-name").textContent = regDraft.name || "Eksik";
            document.getElementById("vreg-preview-role").textContent =
                regDraft.role === "disabled" ? "İhtiyaç Sahibi (Engelli Birey)" : (regDraft.role === "donor" ? "Bağışçı" : "Eksik");
            document.getElementById("vreg-preview-email").textContent = regDraft.email || "Eksik";
            document.getElementById("vreg-preview-phone").textContent = regDraft.phone || "Eksik";
            document.getElementById("vreg-preview-address").textContent = regDraft.address || "Eksik";

            if (data.needs_follow_up && data.follow_up_question) {
                listeningMode = "command";
                if (followupBox) followupBox.style.display = "flex";
                if (followupText) followupText.textContent = data.follow_up_question;
                if (statusText) statusText.textContent = "Eksik bilgi bekleniyor — mikrofonla cevabı söyleyin";
                transcriptInput.value = "";
                speakTurkish(data.follow_up_question);
            } else {
                listeningMode = "confirm";
                if (followupBox) followupBox.style.display = "none";
                if (statusText) statusText.textContent = "Kayıt hazır! 'Evet, onayla' diyebilir veya düğmeye basabilirsiniz.";
                speakTurkish(lastSpeech);
            }
        } catch (err) {
            showToast("Bağlantı hatası oluştu.", "danger");
        } finally {
            if (analyzeBtn) analyzeBtn.disabled = false;
        }
    }

    async function submitRegistration() {
        if (!regDraft || !regDraft.name || !regDraft.email || !regDraft.role) {
            showToast("Lütfen ad soyad, rol ve e-posta bilgilerini tamamlayın.", "warning");
            return;
        }
        if (submitBtn) submitBtn.disabled = true;
        try {
            const resp = await fetch("/api/auth/register", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRF-Token": getCsrfToken()
                },
                body: JSON.stringify({
                    name: regDraft.name,
                    email: regDraft.email,
                    role: regDraft.role,
                    phone: regDraft.phone || "",
                    address: regDraft.address || "",
                    disability_summary: regDraft.disability_summary || "",
                    auto_login: true
                })
            });
            const data = await resp.json();
            if (resp.ok) {
                if (data.csrf_token) setCsrfToken(data.csrf_token);
                localStorage.setItem("user", JSON.stringify(data.user));
                showToast("Sesli kaydınız tamamlandı! Yönlendiriliyorsunuz...");
                speakTurkish("Kaydınız başarıyla tamamlandı. İlanlar sayfasına yönlendiriliyorsunuz.");
                setTimeout(() => { window.location.href = "/listings-view"; }, 1200);
            } else {
                showToast(data.error || "Kayıt tamamlanamadı.", "danger");
            }
        } catch (err) {
            showToast("Sunucu ile bağlantı hatası.", "danger");
        } finally {
            if (submitBtn) submitBtn.disabled = false;
        }
    }

    function startMic() {
        if (isListening && activeSession) {
            activeSession.stop();
            return;
        }
        const session = createTurkishVoiceSession({
            onInterim: (txt) => {
                if (transcriptInput) transcriptInput.value = txt;
            },
            onComplete: (spoken) => {
                stopUI();
                if (!spoken) {
                    if (statusText) statusText.textContent = "Ses algılanamadı — tekrar mikrofona dokunun";
                    return;
                }
                if (listeningMode === "confirm" && regDraft && /^(?:evet|onayla|onaylıyorum|kayıt|tamam)\b/i.test(spoken)) {
                    submitRegistration();
                    return;
                }
                analyzeReg(spoken);
            },
            onError: (errCode) => {
                stopUI();
                if (errCode !== "aborted" && errCode !== "no-speech") {
                    showToast("Mikrofon erişiminde sorun oluştu; metin alanını da kullanabilirsiniz.", "warning");
                }
            }
        });
        if (!session) {
            showToast("Bu tarayıcıda ses tanıma desteklenmiyor; metin kutusunu kullanabilirsiniz.", "warning");
            return;
        }
        activeSession = session;
        isListening = true;
        if (micBtn) micBtn.classList.add("listening");
        if (micIcon) micIcon.className = "fa-solid fa-stop";
        if (statusText) statusText.textContent = "Dinleniyor... Rahatça konuşun (bitince 3 sn bekleyin veya durdurun)";
        session.start();
    }

    openBtn.addEventListener("click", openModal);
    if (closeBtn) closeBtn.addEventListener("click", closeModal);
    modal.addEventListener("click", (e) => { if (e.target === modal) closeModal(); });
    if (micBtn) micBtn.addEventListener("click", startMic);
    if (answerMicBtn) answerMicBtn.addEventListener("click", () => { listeningMode = "command"; startMic(); });
    if (analyzeBtn) analyzeBtn.addEventListener("click", () => analyzeReg(transcriptInput.value));
    if (replayBtn) replayBtn.addEventListener("click", () => speakTurkish(lastSpeech));
    if (submitBtn) submitBtn.addEventListener("click", submitRegistration);
    if (sampleBtn) {
        sampleBtn.addEventListener("click", () => {
            const sample = "Ben Ayşe Demir, görme engelli ihtiyaç sahibiyim, e-postam ayse.demir et gmail nokta com, telefonum 0532 123 45 67, adresim Osmaniye Kadirli Şehit Mustafa Yağız Mahallesi 10. Sokak No 5";
            transcriptInput.value = sample;
            analyzeReg(sample);
        });
    }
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
            openVoiceLabel.textContent = user.role === "disabled" ? "Sesle Talep Aç" : "Sesle Bağış İlanı Aç";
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
                    text: "Merhaba, ben Antalya Muratpaşa'dan arıyorum. Babam için manuel bir tekerlekli sandalyeye ihtiyacımız var, kendisi yaklaşık 85 kilo. Mümkünse katlanabilir olursa arabaya koymamız kolay olur, acil lazım."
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
            btn.className = "px-3 py-1.5 bg-indigo-50 hover:bg-indigo-100 text-indigo-700 border border-indigo-200 rounded-xl text-xs font-semibold transition-colors";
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
                ? "<strong>Kayıtlı İletişim Bilgileri Hazır:</strong> Kayıt sırasında verdiğiniz telefon ve adres otomatik dolduruldu; isterseniz değiştirebilirsiniz."
                : "<strong>KVKK Güvencesi:</strong> Kayıtlı telefon ve adresiniz otomatik alınır; eksikse mikrofonla sesli söyleyebilirsiniz.";
        }
        if (statusText) statusText.textContent = "Konuşmak için mikrofona dokunun";
        stopListeningUI();
        if ("speechSynthesis" in window) window.speechSynthesis.cancel();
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
        if (activeVoiceSession && isListening) {
            activeVoiceSession.stop();
        }
        if ("speechSynthesis" in window) window.speechSynthesis.cancel();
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
                engineBadge.textContent = data.engine === "evren" ? "EVREN AI (Yerli Bulut)" : "Akıllı Yerel Analiz";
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
                    previewExtraWrap.style.display = "inline";
                    previewExtraLabel.textContent = "Detay:";
                    previewExtra.textContent = extras.join(" • ");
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
                statusText.textContent = "Telefon numaranızı söyleyin (bitince 3 sn bekleyin)...";
            } else if (listeningMode === "need_address") {
                statusText.textContent = "Tam teslimat adresinizi söyleyin (bitince 3 sn bekleyin)...";
            } else if (listeningMode === "confirm") {
                statusText.textContent = "Dinleniyor... 'Evet, onayla' veya ek bilginizi söyleyin";
            } else {
                statusText.textContent = "Dinleniyor... Rahatça konuşun (bitince 3 sn bekleyin veya durdurun)";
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

    let currentFontSize = 100;
    let isTtsActive = false;
    let ttsHandler = null;

    if (!a11yToggle) return;

    a11yToggle.addEventListener("click", () => {
        a11yMenu.classList.toggle("active");
    });

    a11yClose.addEventListener("click", () => {
        a11yMenu.classList.remove("active");
    });

    btnIncrease.addEventListener("click", () => {
        if (currentFontSize < 150) {
            currentFontSize += 10;
            document.documentElement.style.fontSize = currentFontSize + "%";
        }
    });

    btnDecrease.addEventListener("click", () => {
        if (currentFontSize > 80) {
            currentFontSize -= 10;
            document.documentElement.style.fontSize = currentFontSize + "%";
        }
    });

    btnContrast.addEventListener("click", () => {
        document.body.classList.toggle("high-contrast");
        const isActive = document.body.classList.contains("high-contrast");
        localStorage.setItem("highContrast", isActive);
    });

    if (localStorage.getItem("highContrast") === "true") {
        document.body.classList.add("high-contrast");
    }

    btnTts.addEventListener("click", () => {
        isTtsActive = !isTtsActive;
        btnTts.innerHTML = isTtsActive ?
            '<i class="fa-solid fa-volume-high"></i> Sesli Okuma (Açık)' :
            '<i class="fa-solid fa-volume-xmark"></i> Sesli Okuma (Kapalı)';

        if (isTtsActive) {
            btnTts.style.backgroundColor = "var(--primary)";
            btnTts.style.color = "white";
            showToast("Sesli asistan aktif. Okunmasını istediğiniz metnin üzerine gelin.", "success");

            ttsHandler = (e) => {
                const tagsToRead = ['P', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'SPAN', 'A', 'BUTTON', 'LI', 'TD'];
                if (tagsToRead.includes(e.target.tagName)) {
                    const textToRead = e.target.innerText || e.target.textContent;
                    if (textToRead && textToRead.trim().length > 0) {
                        window.speechSynthesis.cancel();
                        const utterance = new SpeechSynthesisUtterance(textToRead.trim());
                        utterance.lang = 'tr-TR';
                        utterance.rate = 1.0;
                        window.speechSynthesis.speak(utterance);
                    }
                }
            };
            document.addEventListener('mouseover', ttsHandler);
            document.addEventListener('focusin', ttsHandler);
        } else {
            btnTts.style.backgroundColor = "";
            btnTts.style.color = "";
            window.speechSynthesis.cancel();
            if (ttsHandler) {
                document.removeEventListener('mouseover', ttsHandler);
                document.removeEventListener('focusin', ttsHandler);
            }
            showToast("Sesli asistan kapatıldı.");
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

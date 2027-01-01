// Monthly progress, notifications and where to land after logging a run

    let currentMonth = new Date().getMonth() + 1;
    let currentYear = new Date().getFullYear();
    const monthNames = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

    function shiftMonth(dir) {
        currentMonth += dir;
        if (currentMonth > 12) {
            currentMonth = 1;
            currentYear++;
        } else if (currentMonth < 1) {
            currentMonth = 12;
            currentYear--;
        }
        fetchMonthlyProgress();
    }

    async function fetchMonthlyProgress() {
        const titleEl = document.getElementById("monthly-progress-title");
        if (titleEl) titleEl.innerText = `${monthNames[currentMonth-1]} ${currentYear}`;
        
        try {
            const res = await fetch(`/api/monthly-progress?year=${currentYear}&month=${currentMonth}`);
            const data = await res.json();
            renderMonthlyProgress(data);
        } catch(err) {
            console.error("Error fetching monthly progress", err);
        }
    }

    function renderMonthlyProgress(data) {
        const titleEl = document.getElementById("monthly-progress-title");
        const statsEl = document.getElementById("monthly-progress-stats");
        const barContainer = document.getElementById("monthly-progress-bar-container");
        const barEl = document.getElementById("monthly-progress-bar");
        const targetInput = document.getElementById("input-monthly-target");
        
        if (titleEl) titleEl.innerText = `${monthNames[currentMonth-1]} ${currentYear}`;
        if (targetInput) targetInput.value = data.target_km || "";
        
        if (!statsEl) return;
        
        const now = new Date();
        const isFuture = (data.year > now.getFullYear()) || (data.year === now.getFullYear() && data.month > (now.getMonth() + 1));
        const isCurrent = (data.year === now.getFullYear() && data.month === (now.getMonth() + 1));
        const isPast = !isFuture && !isCurrent;
        
        // Reset bar
        barContainer.style.display = "none";
        
        if (isCurrent) {
            if (data.target_km) {
                let percent = Math.min((data.total_distance / data.target_km) * 100, 100);
                barContainer.style.display = "block";
                barEl.style.width = percent + "%";
                statsEl.innerHTML = `<div><span class="fw-bold rc-primary" style="font-size: 1.05rem;">${data.total_distance}</span> <span class="text-secondary" style="font-size: 0.9rem;">of ${data.target_km} km</span></div>`;
            } else {
                statsEl.innerHTML = `<div><span class="fw-bold rc-primary" style="font-size: 1.05rem;">${data.total_distance} km</span> <button type="button" class="tk-link ms-2" data-action="openGoalModalStop">Set a goal</button></div>`;
            }
        } else if (isPast) {
            let goalHtml = data.target_km ? `<div class="text-secondary mt-1" style="font-size: 0.75rem; opacity: 0.8;">Goal: ${data.target_km} km</div>` : "";
            statsEl.innerHTML = `<div><span class="fw-bold rc-primary" style="font-size: 1.05rem;">${data.total_distance} km</span></div>${goalHtml}`;
        } else if (isFuture) {
            if (data.target_km) {
                statsEl.innerHTML = `<div><span class="fw-bold rc-primary" style="font-size: 1.05rem;">0</span> <span class="text-secondary" style="font-size: 0.9rem;">of ${data.target_km} km</span></div>`;
            } else {
                statsEl.innerHTML = `<div><span class="fw-bold rc-primary" style="font-size: 1.05rem;">0 km</span></div>`;
            }
        }
    }

    function openGoalModal() {
        const modal = new bootstrap.Modal(document.getElementById('monthlyGoalModal'));
        modal.show();
    }

    async function saveMonthlyGoal() {
        const val = document.getElementById("input-monthly-target").value;
        try {
            await fetch('/api/monthly-goals', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content
                },
                body: JSON.stringify({
                    year: currentYear,
                    month: currentMonth,
                    target_km: val ? parseFloat(val) : null
                })
            });
            const modalEl = document.getElementById('monthlyGoalModal');
            const modal = bootstrap.Modal.getInstance(modalEl);
            if(modal) modal.hide();
            fetchMonthlyProgress();
        } catch (err) {
            console.error("Error saving goal", err);
        }
    }

    // Post-Log Navigation Logic
    document.addEventListener('DOMContentLoaded', () => {
        const params = new URLSearchParams(window.location.search);
        const openRunId = params.get('open');
        if (openRunId) {
            switchTab('runs');
            setTimeout(() => {
                const cardDetails = document.getElementById(`runCardDetails-${openRunId}`);
                if (cardDetails) {
                    const cardParent = cardDetails.closest('.run-card-modern') || cardDetails.closest('.run-card');
                    if (cardParent) {
                        cardParent.scrollIntoView({ behavior: 'smooth', block: 'center' });
                        cardParent.style.transition = 'box-shadow 0.3s ease, border 0.3s ease';
                        cardParent.style.boxShadow = '0 0 20px var(--accent-glow)';
                        cardParent.style.border = '1px solid var(--cyan-accent)';
                        setTimeout(() => {
                            cardParent.style.boxShadow = '';
                            cardParent.style.border = '';
                        }, 3000);
                    }
                    if (!cardDetails.classList.contains('show')) {
                        toggleRunCard(openRunId);
                    }
                }
            }, 500);

            const newUrl = window.location.pathname;
            window.history.replaceState({}, document.title, newUrl);
        }
        
        // Ripple Effect
        const pBtn = document.getElementById('primaryLogBtn');
        if (pBtn) {
            pBtn.addEventListener('mousedown', function(e) {
                const btn = e.currentTarget;
                const circle = document.createElement('span');
                const diameter = Math.max(btn.clientWidth, btn.clientHeight);
                const radius = diameter / 2;
                
                const rect = btn.getBoundingClientRect();
                circle.style.width = circle.style.height = `${diameter}px`;
                circle.style.left = `${e.clientX - rect.left - radius}px`;
                circle.style.top = `${e.clientY - rect.top - radius}px`;
                circle.classList.add('ripple');
                
                const existingRipple = btn.querySelector('.ripple');
                if (existingRipple) {
                    existingRipple.remove();
                }
                btn.appendChild(circle);
            });
        }
    
        // Notification Logic (Phase 2)
        const notifBellBtn = document.getElementById('notificationDropdown');
        const notifWrapper = document.getElementById('notificationDropdownWrapper');
        const notifPanel = document.getElementById('notificationPanel');
        const notifBackdrop = document.getElementById('notificationBackdrop');
        const mobileNotifQuery = window.matchMedia('(max-width: 767.98px)');

        function syncNotificationPortal() {
            if (!notifPanel || !notifWrapper) return;
            const isOpen = notifPanel.classList.contains('show');
            if (isOpen && mobileNotifQuery.matches) {
                if (notifPanel.parentElement !== document.body) {
                    document.body.appendChild(notifPanel);
                    notifPanel.dataset.portaled = '1';
                }
                if (notifBackdrop) notifBackdrop.classList.add('show');
            } else {
                if (notifBackdrop) notifBackdrop.classList.remove('show');
                if (notifPanel.dataset.portaled === '1' && notifPanel.parentElement !== notifWrapper) {
                    notifWrapper.appendChild(notifPanel);
                    delete notifPanel.dataset.portaled;
                    notifPanel.style.removeProperty('position');
                    notifPanel.style.removeProperty('inset');
                    notifPanel.style.removeProperty('transform');
                    notifPanel.style.removeProperty('margin');
                }
            }
        }

        if (notifBellBtn && notifPanel) {
            notifBellBtn.addEventListener('show.bs.dropdown', () => {
                if (mobileNotifQuery.matches) {
                    if (notifPanel.parentElement !== document.body) {
                        document.body.appendChild(notifPanel);
                        notifPanel.dataset.portaled = '1';
                    }
                    if (notifBackdrop) notifBackdrop.classList.add('show');
                }
            });
            notifBellBtn.addEventListener('hidden.bs.dropdown', () => {
                if (notifBackdrop) notifBackdrop.classList.remove('show');
                if (notifPanel.dataset.portaled === '1' && notifPanel.parentElement !== notifWrapper) {
                    notifWrapper.appendChild(notifPanel);
                    delete notifPanel.dataset.portaled;
                    notifPanel.style.removeProperty('position');
                    notifPanel.style.removeProperty('inset');
                    notifPanel.style.removeProperty('transform');
                    notifPanel.style.removeProperty('margin');
                }
            });
            if (mobileNotifQuery.addEventListener) {
                mobileNotifQuery.addEventListener('change', syncNotificationPortal);
            }
        }

        if (notifBackdrop && notifBellBtn) {
            notifBackdrop.addEventListener('click', (e) => {
                e.preventDefault();
                e.stopPropagation();
                if (window.bootstrap) {
                    bootstrap.Dropdown.getOrCreateInstance(notifBellBtn).hide();
                }
            });
        }

        const NOTIF_META = {
            SYSTEM:               { icon: 'fa-bullhorn',           color: 'var(--accent)',   label: 'Announcement' },
            PROMO:                { icon: 'fa-star',               color: 'var(--warning)',  label: 'Promo' },
            ALERT:                { icon: 'fa-exclamation-circle', color: 'var(--danger)',   label: 'Alert' },
            FOLLOW:               { icon: 'fa-user-plus',          color: 'var(--accent)',   label: 'New follower' },
            LIKE:                 { icon: 'fa-hands-clapping',     color: 'var(--accent)',   label: 'Cheer' },
            FRIEND_RUN:           { icon: 'fa-running',            color: 'var(--accent)',         label: 'Friend run' },
            LEVEL_UP:             { icon: 'fa-medal',              color: '#EAB308',         label: 'Level up' },
            CHALLENGE_INVITATION: { icon: 'fa-bolt',               color: 'var(--accent)',   label: 'Challenge invite' },
            CHALLENGE_ACCEPTED:   { icon: 'fa-handshake',          color: 'var(--success)',  label: 'Challenge accepted' },
            CHALLENGE_REJECTED:   { icon: 'fa-times-circle',       color: 'var(--text-muted)', label: 'Challenge declined' },
            CHALLENGE_RESULT:     { icon: 'fa-trophy',             color: '#EAB308',         label: 'Challenge result' },
            WORKOUT_COMPLETED:    { icon: 'fa-check-circle',       color: 'var(--success)',  label: 'Workout completed' },
            PLAN_CANCELLED:       { icon: 'fa-calendar-times',     color: 'var(--warning)',  label: 'Plan cancelled' }
        };

        function fetchNotifications() {
            fetch('/api/notifications/unread-count')
                .then(r => {
                    if (!r.ok) return null;
                    return r.json();
                })
                .then(data => {
                    if (!data) return;
                    const badge = document.getElementById('notification-badge');
                    if (badge) {
                        if (data.count > 0) {
                            badge.textContent = data.count > 9 ? '9+' : data.count;
                            badge.style.display = 'block';
                        } else {
                            badge.style.display = 'none';
                        }
                    }
                    if (notifBellBtn) {
                        notifBellBtn.setAttribute('aria-label', data.count > 0 ? `Notifications, ${data.count} unread` : 'Notifications');
                    }
                })
                .catch(() => {}); // silently ignore network errors

            fetch('/api/notifications')
                .then(r => {
                    if (!r.ok) return null;
                    return r.json();
                })
                .then(data => {
                    if (!data) return;
                    const list = document.getElementById('notificationList');
                    const empty = document.getElementById('notificationEmptyState');
                    if (!list || !empty) return;
                    
                    // Clear existing items (keep empty state)
                    Array.from(list.children).forEach(child => {
                        if (child.id !== 'notificationEmptyState') child.remove();
                    });

                    if (!data.notifications || data.notifications.length === 0) {
                        empty.classList.remove('d-none');
                        return;
                    }

                    empty.classList.add('d-none');
                    data.notifications.forEach(n => {
                        const isUnread = !n.read_at;
                        const dateStr = new Date(n.created_at).toLocaleString([], {month:'short', day:'numeric', hour:'2-digit', minute:'2-digit'});
                        const meta = NOTIF_META[n.type] || {
                            icon: 'fa-bell',
                            color: 'var(--cyan-accent)',
                            label: (n.type || 'Notification').replace(/_/g, ' ')
                        };
                        const iconClass = meta.icon;
                        const colorClass = meta.color;
                        const typeLabel = meta.label;

                        const item = document.createElement('div');
                        item.className = `notification-item p-3 border-bottom ${isUnread ? 'unread' : ''}`;
                        item.style = "border-color: var(--premium-border) !important; cursor: pointer;";
                        item.addEventListener('click', () => markAsRead(n.id, item));

                        item.innerHTML = `
                            <div class="d-flex gap-3">
                                <div class="notification-icon" style="color: ${colorClass};">
                                    <i class="fas ${iconClass} mt-1"></i>
                                </div>
                                <div class="flex-grow-1">
                                    <div class="d-flex justify-content-between align-items-center mb-1">
                                        <span style="font-size: 0.65rem; color: ${colorClass}; text-transform: uppercase; font-weight: 700; letter-spacing: 0.5px;">${escapeHtml(typeLabel)}</span>
                                        ${isUnread ? `<div class="unread-dot" style="width: 8px; height: 8px; background-color: var(--cyan-accent); border-radius: 50%;"></div>` : ''}
                                    </div>
                                    <h6 class="mb-1" style="font-size: 0.9rem; color: ${isUnread ? 'var(--text-main)' : 'var(--text-muted)'};">${escapeHtml(n.title)}</h6>
                                    <p class="mb-1" style="font-size: 0.8rem; line-height: 1.4; color: ${isUnread ? 'var(--text-muted)' : 'var(--text-tertiary)'};">${escapeHtml(n.message)}</p>
                                    <small style="font-size: 0.7rem; color: var(--text-tertiary);">${dateStr}</small>
                                </div>
                            </div>
                        `;
                        list.insertBefore(item, empty);
                    });
                })
                .catch(() => {}); // silently ignore network errors
        }

        function notifCsrfToken() {
            return document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '';
        }

        function markAsRead(notifId, element) {
            if (!element.classList.contains('unread')) return;

            fetch(`/api/notifications/${notifId}/read`, { method: 'POST', headers: { 'X-CSRFToken': notifCsrfToken() } })
                .then(r => r.json())
                .then(data => {
                    if (data.success) {
                        element.classList.remove('unread');
                        const dot = element.querySelector('.unread-dot');
                        if (dot) dot.remove();
                        const h6 = element.querySelector('h6');
                        if (h6) h6.style.color = 'var(--text-muted)';
                        const p = element.querySelector('p');
                        if (p) p.style.color = 'var(--text-tertiary)';
                        fetchNotifications(); // Update count
                    }
                });
        }

        window.markAllAsRead = function(e) {
            e.preventDefault();
            e.stopPropagation();
            fetch('/api/notifications/read-all', { method: 'POST', headers: { 'X-CSRFToken': notifCsrfToken() } })
                .then(r => r.json())
                .then(data => {
                    if (data.success) fetchNotifications();
                });
        };

        // Initialize fetching on page load and every 60s
        fetchNotifications();
        setInterval(fetchNotifications, 60000);

    });

/**
 * Martin Staneslavos Construction - Interaction Scripts
 */

document.addEventListener('DOMContentLoaded', () => {
    
    // --- Header Scroll Effect ---
    const header = document.getElementById('header');
    
    if (header) {
        window.addEventListener('scroll', () => {
            if (window.scrollY > 50) {
                header.classList.add('scrolled');
            } else {
                header.classList.remove('scrolled');
            }
        });
    }

    // --- Mobile Menu Toggle ---
    const mobileToggle = document.getElementById('mobile-toggle');
    const navList = document.querySelector('.nav-list');
    
    if (mobileToggle && navList) {
        mobileToggle.addEventListener('click', () => {
            navList.classList.toggle('active');
            const icon = mobileToggle.querySelector('i');
            if (!icon) return;
            if(navList.classList.contains('active')) {
                icon.classList.remove('fa-bars');
                icon.classList.add('fa-times');
            } else {
                icon.classList.remove('fa-times');
                icon.classList.add('fa-bars');
            }
        });
    }

    // Close menu on link click
    if (navList && mobileToggle) {
        document.querySelectorAll('.nav-link').forEach(link => {
            link.addEventListener('click', () => {
                navList.classList.remove('active');
                const icon = mobileToggle.querySelector('i');
                if (!icon) return;
                icon.classList.remove('fa-times');
                icon.classList.add('fa-bars');
            });
        });
    }

    // --- FAQ Accordion ---
    const faqItems = document.querySelectorAll('.faq-item');
    faqItems.forEach(item => {
        const question = item.querySelector('.faq-question');
        question.addEventListener('click', () => {
            // Close others
            faqItems.forEach(other => {
                if(other !== item) other.classList.remove('active');
            });
            // Toggle current
            item.classList.toggle('active');
        });
    });

    // --- Feedback Form Toggle ---
    const toggleBtn = document.getElementById('toggleFeedbackBtn');
    const formContainer = document.getElementById('feedbackFormContainer');
    
    if(toggleBtn && formContainer) {
        toggleBtn.addEventListener('click', () => {
            if(formContainer.style.display === 'none') {
                formContainer.style.display = 'block';
                toggleBtn.innerText = 'Close Feedback Form';
            } else {
                formContainer.style.display = 'none';
                toggleBtn.innerText = 'Submit Your Feedback';
            }
        });
    }

    // --- Reviews API Integration ---
    const feedbackForm = document.getElementById('feedbackForm');
    const feedbackStatus = document.getElementById('feedbackStatus');
    const testimonialsGrid = document.getElementById('testimonialsGrid');
    const reviewRatingInput = document.getElementById('reviewRating');
    const starRatingButtons = document.querySelectorAll('.star-rating-btn');
    const siteOfferText = document.getElementById('siteOfferText');
    const heroOfferText = document.getElementById('heroOfferText');
    const siteOfferTimer = document.getElementById('siteOfferTimer');
    const heroOfferTimer = document.getElementById('heroOfferTimer');
    const ratePerSqftText = document.getElementById('ratePerSqftText');
    const REVIEWS_API_URL = window.location.protocol === 'file:'
        ? 'http://127.0.0.1:5000/api/reviews'
        : '/api/reviews';
    const SITE_CONTENT_API_URL = window.location.protocol === 'file:'
        ? 'http://127.0.0.1:5000/api/site-content'
        : '/api/site-content';
    const PRICING_API_URL = window.location.protocol === 'file:'
        ? 'http://127.0.0.1:5000/api/pricing'
        : '/api/pricing';
    let offerCountdownInterval = null;

    const renderStars = (rating) => {
        const safeRating = Number(rating) || 0;
        return Array.from({ length: 5 }, (_, i) => (
            `<i class="fas fa-star" style="opacity:${i < safeRating ? '1' : '0.28'};"></i>`
        )).join('');
    };

    const escapeHtml = (value) => String(value ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');

    const renderReviews = (reviews) => {
        if (!testimonialsGrid || !Array.isArray(reviews) || !reviews.length) return;
        const dynamicCards = reviews.map((item) => {
            const safeName = escapeHtml(item.name);
            const safeReviewText = escapeHtml(item.review_text);
            const safePlace = escapeHtml(item.place_name);
            const safeLocation = escapeHtml(item.location);
            const safeRating = Math.max(1, Math.min(5, Number(item.rating) || 1));
            return `
                <div class="testimonial-card reveal-up active">
                    <div class="rating">${renderStars(safeRating)}</div>
                    <p class="testimonial-text">"${safeReviewText}"</p>
                    <div class="client-info">
                        <h5 class="client-name">${safeName}</h5>
                        <span class="client-role">${safePlace}, ${safeLocation}</span>
                    </div>
                </div>
            `;
        }).join('');
        testimonialsGrid.innerHTML = dynamicCards;
        testimonialsGrid.querySelectorAll('.reveal-up, .reveal-fade').forEach((el) => el.classList.add('active'));
        setupTestimonialsCarousel();
    };

    const setupTestimonialsCarousel = () => {
        if (!testimonialsGrid) return;

        const controls = document.getElementById('testimonialsControls');
        const dotsContainer = document.getElementById('testimonialsDots');
        const prevBtn = document.getElementById('testimonialsPrev');
        const nextBtn = document.getElementById('testimonialsNext');

        const cards = Array.from(testimonialsGrid.querySelectorAll('.testimonial-card'));
        const shouldCarousel = cards.length > 3;

        testimonialsGrid.classList.toggle('is-carousel', shouldCarousel);
        if (!controls || !dotsContainer || !prevBtn || !nextBtn) return;

        controls.style.display = shouldCarousel ? 'flex' : 'none';
        dotsContainer.innerHTML = '';
        if (!shouldCarousel) {
            testimonialsGrid.onscroll = null;
            prevBtn.onclick = null;
            nextBtn.onclick = null;
            return;
        }

        const getCardStep = () => {
            const first = cards[0];
            if (!first) return 320;
            const rect = first.getBoundingClientRect();
            const styles = window.getComputedStyle(testimonialsGrid);
            const gap = Number.parseFloat(styles.columnGap || styles.gap || '0') || 0;
            return rect.width + gap;
        };

        const getActiveIndex = () => {
            const left = testimonialsGrid.scrollLeft;
            let bestIndex = 0;
            let bestDist = Number.POSITIVE_INFINITY;
            cards.forEach((card, idx) => {
                const dist = Math.abs(card.offsetLeft - left);
                if (dist < bestDist) {
                    bestDist = dist;
                    bestIndex = idx;
                }
            });
            return bestIndex;
        };

        const scrollToIndex = (idx) => {
            const card = cards[idx];
            if (!card) return;
            testimonialsGrid.scrollTo({ left: card.offsetLeft, behavior: 'smooth' });
        };

        const renderDots = () => {
            cards.forEach((_card, idx) => {
                const dot = document.createElement('button');
                dot.type = 'button';
                dot.className = 'testimonials-dot';
                dot.setAttribute('aria-label', `Go to review ${idx + 1}`);
                dot.addEventListener('click', () => scrollToIndex(idx));
                dotsContainer.appendChild(dot);
            });
        };

        const updateDots = () => {
            const activeIndex = getActiveIndex();
            Array.from(dotsContainer.children).forEach((node, idx) => {
                node.classList.toggle('is-active', idx === activeIndex);
            });
        };

        renderDots();
        updateDots();

        prevBtn.onclick = () => {
            testimonialsGrid.scrollBy({ left: -getCardStep(), behavior: 'smooth' });
        };
        nextBtn.onclick = () => {
            testimonialsGrid.scrollBy({ left: getCardStep(), behavior: 'smooth' });
        };
        testimonialsGrid.onscroll = () => {
            window.requestAnimationFrame(updateDots);
        };

        if (!window.__msTestimonialsResizeBound) {
            window.__msTestimonialsResizeBound = true;
            window.addEventListener('resize', () => {
                const grid = document.getElementById('testimonialsGrid');
                const dots = document.getElementById('testimonialsDots');
                if (!grid || !dots) return;
                const cardsNow = Array.from(grid.querySelectorAll('.testimonial-card'));
                if (cardsNow.length <= 3) return;
                window.requestAnimationFrame(() => {
                    Array.from(dots.children).forEach((node) => node.classList.remove('is-active'));
                    const left = grid.scrollLeft;
                    let bestIndex = 0;
                    let bestDist = Number.POSITIVE_INFINITY;
                    cardsNow.forEach((card, idx) => {
                        const dist = Math.abs(card.offsetLeft - left);
                        if (dist < bestDist) {
                            bestDist = dist;
                            bestIndex = idx;
                        }
                    });
                    const active = dots.children[bestIndex];
                    if (active) active.classList.add('is-active');
                });
            });
        }
    };

    const loadReviews = async () => {
        try {
            const response = await fetch(REVIEWS_API_URL, { cache: 'no-store' });
            if (!response.ok) {
                if (feedbackStatus) feedbackStatus.textContent = 'Unable to load latest reviews right now.';
                return;
            }
            const data = await response.json();
            if (data && Array.isArray(data.reviews)) {
                renderReviews(data.reviews);
            }
        } catch (_) {
            if (feedbackStatus) feedbackStatus.textContent = 'Review service is temporarily unavailable.';
        }
    };

    const hideOfferTimer = () => {
        [siteOfferTimer, heroOfferTimer].forEach((node) => {
            if (!node) return;
            node.textContent = '';
            node.classList.remove('is-visible');
        });
    };

    const updateOfferTimer = (expiresAt) => {
        if (!expiresAt) {
            hideOfferTimer();
            return;
        }

        const expiryDate = new Date(expiresAt);
        if (Number.isNaN(expiryDate.getTime())) {
            hideOfferTimer();
            return;
        }

        const tick = () => {
            const diffMs = expiryDate.getTime() - Date.now();
            if (diffMs <= 0) {
                clearInterval(offerCountdownInterval);
                offerCountdownInterval = null;
                hideOfferTimer();
                return;
            }

            const totalSeconds = Math.floor(diffMs / 1000);
            const days = Math.floor(totalSeconds / 86400);
            const hours = Math.floor((totalSeconds % 86400) / 3600);
            const minutes = Math.floor((totalSeconds % 3600) / 60);

            let label = '';
            if (days > 0) {
                label = `Ends in ${days}d ${hours}h`;
            } else if (hours > 0) {
                label = `Ends in ${hours}h ${minutes}m`;
            } else {
                label = `Ends in ${minutes}m`;
            }

            [siteOfferTimer, heroOfferTimer].forEach((node) => {
                if (!node) return;
                node.textContent = label;
                node.classList.add('is-visible');
            });
        };

        tick();
        if (offerCountdownInterval) clearInterval(offerCountdownInterval);
        offerCountdownInterval = setInterval(tick, 1000);
    };

    const applySiteOffer = (offerText, offerExpiresAt = null) => {
        const safeOffer = String(offerText || '').trim();
        if (!safeOffer) return;
        if (siteOfferText) siteOfferText.textContent = safeOffer;
        if (heroOfferText) {
            const firstSegment = safeOffer.split(' - ')[0].trim() || safeOffer;
            const shortOffer = firstSegment.length > 44
                ? `${firstSegment.slice(0, 41).trimEnd()}...`
                : firstSegment;
            heroOfferText.textContent = shortOffer;
        }
        updateOfferTimer(offerExpiresAt);
    };

    const loadSiteContent = async () => {
        if (!siteOfferText && !heroOfferText) return;
        try {
            const response = await fetch(SITE_CONTENT_API_URL, { cache: 'no-store' });
            if (!response.ok) return;
            const data = await response.json();
            applySiteOffer(data?.offer_text, data?.offer_expires_at || null);
        } catch (_) {
            // Keep existing fallback text in markup
        }
    };

    const formatInr = (value) => {
        const numeric = Number(value) || 0;
        return new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 }).format(numeric);
    };

    const loadPricing = async () => {
        if (!ratePerSqftText) return;
        try {
            const response = await fetch(PRICING_API_URL, { cache: 'no-store' });
            if (!response.ok) return;
            const data = await response.json().catch(() => ({}));
            const minRate = Number(data?.rate_per_sqft_min) || 0;
            const maxRate = Number(data?.rate_per_sqft_max) || 0;
            const updatedAt = String(data?.updated_at || '').trim();
            if (!minRate || !maxRate) return;
            const safeUpdated = escapeHtml(updatedAt);
            const suffix = safeUpdated ? ` (updated ${safeUpdated})` : '';
            ratePerSqftText.innerHTML = `Typical rate: <strong>₹${formatInr(minRate)}–₹${formatInr(maxRate)} / sq ft</strong>${suffix}`;
        } catch (_) {
            // keep placeholder
        }
    };

    const paintStarRating = (rating, preview = false) => {
        const safeRating = Math.max(0, Math.min(5, Number(rating) || 0));
        if (reviewRatingInput && !preview) {
            reviewRatingInput.value = safeRating ? String(safeRating) : '';
        }

        starRatingButtons.forEach((button, index) => {
            const isActive = index < safeRating;
            button.classList.toggle('is-active', isActive && !preview);
            button.classList.toggle('is-preview', isActive && preview);
            if (!preview) {
                button.setAttribute('aria-pressed', String(isActive));
            }
            const icon = button.querySelector('i');
            if (icon) {
                icon.classList.toggle('fa-solid', isActive);
                icon.classList.toggle('fa-regular', !isActive);
            }
        });
    };

    const updateStarRating = (rating) => {
        paintStarRating(rating, false);
    };

    const previewStarRating = (rating) => {
        paintStarRating(rating, true);
    };

    if (starRatingButtons.length) {
        starRatingButtons.forEach((button) => {
            button.addEventListener('click', () => {
                updateStarRating(button.dataset.rating);
            });
            button.addEventListener('mouseenter', () => {
                previewStarRating(button.dataset.rating);
            });
            button.addEventListener('focus', () => {
                previewStarRating(button.dataset.rating);
            });
            button.addEventListener('mouseleave', () => {
                updateStarRating(reviewRatingInput?.value || 0);
            });
            button.addEventListener('blur', () => {
                updateStarRating(reviewRatingInput?.value || 0);
            });
        });
        updateStarRating(reviewRatingInput?.value || 0);
    }

    if (feedbackForm) {
        feedbackForm.addEventListener('submit', async (e) => {
            e.preventDefault();
            const consentChecked = Boolean(document.getElementById('reviewConsent')?.checked);
            const payload = {
                name: document.getElementById('reviewerName')?.value.trim(),
                phone: document.getElementById('reviewerPhone')?.value.trim(),
                place_name: document.getElementById('reviewPlace')?.value.trim(),
                location: document.getElementById('reviewLocation')?.value.trim(),
                rating: Number(document.getElementById('reviewRating')?.value || 0),
                review_text: document.getElementById('reviewText')?.value.trim(),
                consent: consentChecked
            };

            if (!payload.name || !payload.phone || !payload.place_name || !payload.location || !payload.rating || !payload.review_text || !consentChecked) {
                if (feedbackStatus) feedbackStatus.textContent = 'Please fill all review fields.';
                return;
            }

            const btn = feedbackForm.querySelector('button[type="submit"]');
            const originalText = btn?.innerText || 'Post Review';
            if (btn) {
                btn.innerText = 'Posting...';
                btn.disabled = true;
            }
            if (feedbackStatus) feedbackStatus.textContent = '';

            try {
                const response = await fetch(REVIEWS_API_URL, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload)
                });

                if (!response.ok) {
                    const data = await response.json().catch(() => ({}));
                    throw new Error(data.error || 'Review submit failed');
                }

                const data = await response.json().catch(() => ({}));
                if (feedbackStatus) {
                    if (data?.storage === 'file') {
                        const suffix = data?.db_error ? ` (saved locally: ${data.db_error})` : ' (saved locally).';
                        feedbackStatus.textContent = `Review posted successfully${suffix}`;
                    } else {
                        feedbackStatus.textContent = 'Review posted successfully.';
                    }
                }
                feedbackForm.reset();
                updateStarRating(0);
                await loadReviews();
                if (toggleBtn) {
                    toggleBtn.innerText = 'Thanks! Review posted';
                    setTimeout(() => {
                        if (toggleBtn && (!formContainer || formContainer.style.display !== 'none')) {
                            toggleBtn.innerText = 'Submit Your Feedback';
                        }
                    }, 3500);
                }
            } catch (error) {
                if (feedbackStatus) feedbackStatus.textContent = error.message || 'Could not connect to review API. Please try again.';
            } finally {
                if (btn) {
                    btn.innerText = originalText;
                    btn.disabled = false;
                }
            }
        });
    }

    loadSiteContent();
    loadPricing();
    loadReviews();

    // --- Scroll Reveal Animations ---
    const revealElements = document.querySelectorAll('.reveal-up, .reveal-fade');
    const revealOptions = { rootMargin: "0px 0px -50px 0px", threshold: 0.1 };

    const revealObserver = new IntersectionObserver((entries, observer) => {
        entries.forEach(entry => {
            if (entry.isIntersecting) {
                entry.target.classList.add('active');
                observer.unobserve(entry.target);
            }
        });
    }, revealOptions);

    revealElements.forEach(el => revealObserver.observe(el));

    // --- Projects Sync (count + first 3 on home) ---
    const projectsCompletedEl = document.getElementById('projectsCompleted');
    const homeProjectsGrid = document.getElementById('homeProjectsGrid');
    const projectsPageGrid = document.getElementById('projectsPageGrid');
    const shouldLoadProjects = Boolean(projectsCompletedEl || homeProjectsGrid || projectsPageGrid);
    const PROJECTS_COMPLETED_API_URL = window.location.protocol === 'file:'
        ? 'http://127.0.0.1:5000/api/stats/projects-completed'
        : '/api/stats/projects-completed';
    const PROJECTS_API_URL = window.location.protocol === 'file:'
        ? 'http://127.0.0.1:5000/api/projects'
        : '/api/projects';

    const toProjectImageUrl = (photoUrl) => {
        if (!photoUrl) return '';
        if (/^https?:\/\//i.test(photoUrl)) return photoUrl;
        const normalizedPath = String(photoUrl).replace(/^\/+/, '');
        return window.location.protocol === 'file:'
            ? `http://127.0.0.1:5000/${normalizedPath}`
            : `/${normalizedPath}`;
    };

    const renderProjectCards = (projects) => {
        if (!Array.isArray(projects) || !projects.length) {
            return `
                <div class="gallery-item">
                    <div class="gallery-info-bottom">
                        <h4>No projects available yet</h4>
                        <p class="project-desc">Project photos will appear here after they are added from the admin panel.</p>
                    </div>
                </div>
            `;
        }

        return projects.map((project) => {
            const safeName = escapeHtml(project.project_name || 'Project');
            const safeLocation = escapeHtml(project.location || 'Kerala');
            const safeCategory = escapeHtml(project.category || 'Construction');
            const imageUrl = escapeHtml(encodeURI(toProjectImageUrl(project.photo_url || '')));

            return `
                <div class="gallery-item reveal-up">
                    ${imageUrl
                        ? `<a class="gallery-img-link" href="${imageUrl}" target="_blank" rel="noopener noreferrer" aria-label="Open full image: ${safeName}">
                                <div class="gallery-img-container" style="background-image: url('${imageUrl}');"></div>
                           </a>`
                        : `<div class="gallery-img-container empty"></div>`
                    }
                    <div class="gallery-info-bottom">
                        <h4>${safeName}</h4>
                        <span class="gold-text">${safeCategory}</span>
                        <p class="project-desc">${safeLocation}</p>
                    </div>
                </div>
            `;
        }).join('');
    };

    const activateProjectCards = (container) => {
        if (!container) return;
        container.querySelectorAll('.reveal-up, .reveal-fade').forEach((el) => {
            el.classList.add('active');
        });
    };

    const syncProjectsSection = async () => {
        if (!shouldLoadProjects) return;

        let hasManualOverride = false;
        if (projectsCompletedEl) {
            try {
                const response = await fetch(PROJECTS_COMPLETED_API_URL, { cache: 'no-store' });
                if (response.ok) {
                    const data = await response.json();
                    const rawValue = data?.value;
                    if (rawValue !== null && rawValue !== undefined && String(rawValue).trim() !== '') {
                        const manualValue = Number(rawValue);
                        if (Number.isFinite(manualValue) && manualValue >= 0) {
                            projectsCompletedEl.textContent = String(manualValue);
                            hasManualOverride = true;
                        }
                    }
                }
            } catch (_) {
                // Ignore and continue with automatic detection
            }
        }

        try {
            const response = await fetch(PROJECTS_API_URL, { cache: 'no-store' });
            if (!response.ok) throw new Error('Failed to load projects');
            const data = await response.json();
            const allProjects = Array.isArray(data?.projects) ? data.projects : [];
            const sortedProjects = [...allProjects].sort((a, b) => {
                const aTime = Date.parse(a?.created_at || '') || 0;
                const bTime = Date.parse(b?.created_at || '') || 0;
                if (bTime !== aTime) return bTime - aTime;
                const aId = Number(a?.id) || 0;
                const bId = Number(b?.id) || 0;
                return bId - aId;
            });

            if (projectsCompletedEl && !hasManualOverride) {
                projectsCompletedEl.textContent = String(sortedProjects.length);
            }

            if (homeProjectsGrid) {
                homeProjectsGrid.innerHTML = renderProjectCards(sortedProjects.slice(0, 3));
                activateProjectCards(homeProjectsGrid);
            }

            if (projectsPageGrid) {
                projectsPageGrid.innerHTML = renderProjectCards(sortedProjects);
                activateProjectCards(projectsPageGrid);
            }
        } catch (_) {
            if (homeProjectsGrid && !homeProjectsGrid.children.length) {
                homeProjectsGrid.innerHTML = renderProjectCards([]);
            }
            if (projectsPageGrid && !projectsPageGrid.children.length) {
                projectsPageGrid.innerHTML = renderProjectCards([]);
            }
        }
    };

    if (shouldLoadProjects) {
        syncProjectsSection();
    }

    // --- Smooth Scrolling ---
    document.querySelectorAll('a[href^="#"]').forEach(anchor => {
        anchor.addEventListener('click', function (e) {
            const targetId = this.getAttribute('href');
            if(targetId === '#' || !targetId) return;
            
            const targetElement = document.querySelector(targetId);
            if (targetElement) {
                e.preventDefault();
                const headerOffset = 80;
                const elementPosition = targetElement.getBoundingClientRect().top;
                const offsetPosition = elementPosition + window.pageYOffset - headerOffset;
                window.scrollTo({ top: offsetPosition, behavior: "smooth" });
            }
        });
    });

    // --- Consultation form: Project Work "Other" toggle ---
    const consultProjectSelect = document.getElementById('consultProject');
    const consultProjectOtherWrap = document.getElementById('consultProjectOtherWrap');
    const consultProjectOtherInput = document.getElementById('consultProjectOther');
    if (consultProjectSelect && consultProjectOtherWrap && consultProjectOtherInput) {
        const toggleOther = () => {
            const isOther = consultProjectSelect.value === 'Other';
            consultProjectOtherWrap.style.display = isOther ? 'block' : 'none';
            consultProjectOtherInput.required = isOther;
            if (!isOther) consultProjectOtherInput.value = '';
        };

        consultProjectSelect.addEventListener('change', toggleOther);
        toggleOther();
    }

    // --- Consultation Form Submission (Contact page) ---
    const contactForm = document.getElementById('contactForm');
    const consultStatus = document.getElementById('consultStatus');
    const consultEstimate = document.getElementById('consultEstimate');
    const CONSULT_API_URL = window.location.protocol === 'file:'
        ? 'http://127.0.0.1:5000/api/consultations'
        : '/api/consultations';
    const ESTIMATE_API_URL = window.location.protocol === 'file:'
        ? 'http://127.0.0.1:5000/api/estimate'
        : '/api/estimate';
    const WHATSAPP_QUOTE_API_URL = window.location.protocol === 'file:'
        ? 'http://127.0.0.1:5000/api/whatsapp/quote'
        : '/api/whatsapp/quote';

    const setConsultStatus = (message) => {
        if (consultStatus) consultStatus.textContent = message || '';
    };

    const setConsultStatusHtml = (html) => {
        if (consultStatus) consultStatus.innerHTML = html || '';
    };

    const setEstimateStatus = (message) => {
        if (consultEstimate) consultEstimate.textContent = message || '';
    };

    const loadEstimate = async (sqftValue) => {
        const sqft = Number(sqftValue || 0);
        if (!consultEstimate) return;
        if (!sqftValue) {
            setEstimateStatus('');
            return;
        }
        if (!Number.isFinite(sqft) || sqft <= 0) {
            setEstimateStatus('Enter a valid sqft to see estimate.');
            return;
        }

        try {
            const response = await fetch(`${ESTIMATE_API_URL}?sqft=${encodeURIComponent(String(sqft))}`, { cache: 'no-store' });
            const data = await response.json().catch(() => null);
            if (!response.ok) {
                const message = (data && data.error) ? data.error : 'Could not estimate.';
                setEstimateStatus(message);
                return;
            }

            const minCost = Number(data.estimated_cost_min) || 0;
            const maxCost = Number(data.estimated_cost_max) || 0;
            const minRate = Number(data.rate_per_sqft_min) || 0;
            const maxRate = Number(data.rate_per_sqft_max) || 0;
            const updatedAt = String(data.updated_at || '').trim();
            const suffix = updatedAt ? ` (updated ${updatedAt})` : '';
            setEstimateStatus(`Estimate: ₹${formatInr(minCost)}–₹${formatInr(maxCost)} @ ₹${formatInr(minRate)}–₹${formatInr(maxRate)}/sq ft${suffix}`);
        } catch (_) {
            setEstimateStatus('Could not reach server for estimate. Start backend.');
        }
    };

    if (contactForm) {
        const consultSqftInput = document.getElementById('consultSqft');
        if (consultSqftInput) {
            consultSqftInput.addEventListener('input', () => {
                loadEstimate(consultSqftInput.value.trim());
            });
        }

        contactForm.addEventListener('submit', async (e) => {
            e.preventDefault();
            setConsultStatus('');
            setConsultStatusHtml('');

            const btn = contactForm.querySelector('button[type="submit"]') || contactForm.querySelector('button');
            const originalText = btn ? btn.innerText : '';
            if (btn) {
                btn.innerText = 'Sending...';
                btn.disabled = true;
            }

            const name = (document.getElementById('consultName')?.value || '').trim();
            const email = (document.getElementById('consultEmail')?.value || '').trim();
            const placeName = (document.getElementById('consultPlace')?.value || '').trim();
            const phone = (document.getElementById('consultPhone')?.value || '').trim();
            const budget = (document.getElementById('consultBudget')?.value || '').trim();
            const sqft = (document.getElementById('consultSqft')?.value || '').trim();

            const projectSelectValue = (document.getElementById('consultProject')?.value || '').trim();
            const projectOtherValue = (document.getElementById('consultProjectOther')?.value || '').trim();
            const projectWork = projectSelectValue === 'Other' ? projectOtherValue : projectSelectValue;

            try {
                const response = await fetch(CONSULT_API_URL, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        name,
                        email,
                        project_work: projectWork,
                        place_name: placeName,
                        phone,
                        budget,
                        sqft
                    })
                });

                const data = await response.json().catch(() => null);
                if (!response.ok) {
                    const message = (data && data.error) ? data.error : 'Failed to send. Please try again.';
                    setConsultStatus(message);
                    return;
                }

                const quoteId = (data && data.quote_id) ? String(data.quote_id).trim() : "";
                if (quoteId) {
                    const safeQuote = escapeHtml(quoteId);
                    setConsultStatusHtml(`Success! Your Quote ID is <strong>${safeQuote}</strong>. We will contact you shortly.`);
                    try {
                        const waResp = await fetch(`${WHATSAPP_QUOTE_API_URL}?quote_id=${encodeURIComponent(quoteId)}`, { cache: 'no-store' });
                        const waData = await waResp.json().catch(() => null);
                        if (waResp.ok && waData?.wa_url) {
                            const safeUrl = escapeHtml(String(waData.wa_url));
                            setConsultStatusHtml(`Success! Your Quote ID is <strong>${safeQuote}</strong>. <a href="${safeUrl}" target="_blank" rel="noopener noreferrer" class="gold-text">Send on WhatsApp</a>`);
                        }
                    } catch (_) {
                        // best-effort
                    }
                } else {
                    setConsultStatus('Success! We will contact you shortly.');
                }
                contactForm.reset();
                setEstimateStatus('');
            } catch (error) {
                setConsultStatus('Could not reach server. Please try again after starting the backend.');
            } finally {
                if (btn) {
                    btn.innerText = originalText;
                    btn.disabled = false;
                }
            }
        });
    }

    // --- Form Submissions Mock (fallback for other forms) ---
    const forms = document.querySelectorAll('form');
    forms.forEach(form => {
        if (form.id === 'feedbackForm' || form.id === 'contactForm') return;
        form.addEventListener('submit', (e) => {
            e.preventDefault();
            const btn = form.querySelector('button');
            const originalText = btn.innerText;
            btn.innerText = 'Processing...';
            btn.disabled = true;
            
            setTimeout(() => {
                alert('Success! Your message has been received.');
                form.reset();
                btn.innerText = originalText;
                btn.disabled = false;
            }, 1000);
        });
    });
});

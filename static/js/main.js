/* ==========================================================================
   VIONA HOTEL & SPA — CMS JavaScript
   Hero Slider, Mobil Menü, Form Validasyonu, WhatsApp Pulse, Admin
   ========================================================================== */

(function () {
  'use strict';

  // ----- DOM Hazır -----
  document.addEventListener('DOMContentLoaded', function () {

    /* ======================================================================
       HERO SLIDER
       ====================================================================== */
    const heroSlider = document.querySelector('.hero-slider');
    if (heroSlider) {
      const slides = heroSlider.querySelectorAll('.hero-slide');
      const dots = heroSlider.querySelectorAll('.hero-dot');
      let currentIndex = 0;
      let slideInterval;
      const SLIDE_DURATION = 6000; // 6 saniye

      function goToSlide(index) {
        if (index === currentIndex || slides.length === 0) return;
        slides[currentIndex].classList.remove('active');
        if (dots.length) dots[currentIndex].classList.remove('active');
        currentIndex = ((index % slides.length) + slides.length) % slides.length;
        slides[currentIndex].classList.add('active');
        if (dots.length) dots[currentIndex].classList.add('active');
      }

      function nextSlide() {
        goToSlide(currentIndex + 1);
      }

      function startSlider() {
        stopSlider();
        slideInterval = setInterval(nextSlide, SLIDE_DURATION);
      }

      function stopSlider() {
        if (slideInterval) {
          clearInterval(slideInterval);
          slideInterval = null;
        }
      }

      // Dot tıklamaları
      if (dots.length) {
        dots.forEach(function (dot, i) {
          dot.addEventListener('click', function () {
            goToSlide(i);
            startSlider(); // reset timer
          });
        });
      }

      // İlk slide aktif
      if (slides.length > 0 && !slides[0].classList.contains('active')) {
        slides[0].classList.add('active');
      }

      // Otomatik geçiş başlat
      if (slides.length > 1) {
        startSlider();
      }

      // Hover'da durdur
      heroSlider.addEventListener('mouseenter', stopSlider);
      heroSlider.addEventListener('mouseleave', function () {
        if (slides.length > 1) startSlider();
      });

      // Touch swipe desteği
      let touchStartX = 0;
      let touchEndX = 0;

      heroSlider.addEventListener('touchstart', function (e) {
        touchStartX = e.changedTouches[0].screenX;
      }, { passive: true });

      heroSlider.addEventListener('touchend', function (e) {
        touchEndX = e.changedTouches[0].screenX;
        const diff = touchStartX - touchEndX;
        if (Math.abs(diff) > 50) {
          if (diff > 0) {
            goToSlide(currentIndex + 1);
          } else {
            goToSlide(currentIndex - 1);
          }
          startSlider();
        }
      });
    }

    /* ======================================================================
       MOBİL MENÜ TOGGLE
       ====================================================================== */
    const navbarToggler = document.querySelector('.navbar-toggler');
    const navbarCollapse = document.querySelector('.navbar-collapse');

    if (navbarToggler && navbarCollapse) {
      // Bootstrap kendi toggle'ını yönetir, ek olarak body scroll kilidi
      navbarToggler.addEventListener('click', function () {
        document.body.classList.toggle('menu-open');
      });

      // Menü dışına tıklayınca kapat (mobil)
      document.addEventListener('click', function (e) {
        if (!navbarCollapse.contains(e.target) && !navbarToggler.contains(e.target)) {
          const bsCollapse = bootstrap.Collapse.getInstance(navbarCollapse);
          if (bsCollapse && navbarCollapse.classList.contains('show')) {
            bsCollapse.hide();
            document.body.classList.remove('menu-open');
          }
        }
      });

      // Nav linklerine tıklayınca kapat
      navbarCollapse.querySelectorAll('.nav-link').forEach(function (link) {
        link.addEventListener('click', function () {
          const bsCollapse = bootstrap.Collapse.getInstance(navbarCollapse);
          if (bsCollapse && navbarCollapse.classList.contains('show')) {
            bsCollapse.hide();
            document.body.classList.remove('menu-open');
          }
        });
      });
    }

    /* ======================================================================
       NAVBAR SCROLL EFFECT
       ====================================================================== */
    const navbarViona = document.querySelector('.navbar-viona');
    if (navbarViona) {
      function onScroll() {
        if (window.scrollY > 20) {
          navbarViona.classList.add('scrolled');
        } else {
          navbarViona.classList.remove('scrolled');
        }
      }
      window.addEventListener('scroll', onScroll, { passive: true });
      onScroll(); // ilk durum
    }

    /* ======================================================================
       WHATSAPP BUTTON PULSE (3 kere, sonra dur)
       ====================================================================== */
    const waButton = document.querySelector('.whatsapp-float');
    if (waButton) {
      let pulseCount = 0;
      const MAX_PULSES = 3;
      const PULSE_INTERVAL = 2000;

      function doPulse() {
        if (pulseCount >= MAX_PULSES) return;
        waButton.classList.add('pulse');
        pulseCount++;
        setTimeout(function () {
          waButton.classList.remove('pulse');
        }, 600);
      }

      // İlk pulse hemen
      setTimeout(doPulse, 1500);

      // Sonraki pulse'lar
      const pulseTimer = setInterval(function () {
        if (pulseCount >= MAX_PULSES) {
          clearInterval(pulseTimer);
          return;
        }
        doPulse();
      }, PULSE_INTERVAL);

      // Hover'da pulse'ı durdur
      waButton.addEventListener('mouseenter', function () {
        // pulse bittiğinde temiz timer
      });
    }

    /* ======================================================================
       TARİH SEÇİCİ MİN/MAX MANTIĞI
       ====================================================================== */
    const checkinInput = document.getElementById('checkin');
    const checkoutInput = document.getElementById('checkout');

    if (checkinInput && checkoutInput) {
      // Bugünün tarihini min olarak ata
      const today = new Date().toISOString().split('T')[0];
      checkinInput.setAttribute('min', today);

      checkinInput.addEventListener('change', function () {
        checkoutInput.setAttribute('min', checkinInput.value);
        if (checkoutInput.value && checkoutInput.value <= checkinInput.value) {
          checkoutInput.value = '';
        }
      });

      checkoutInput.addEventListener('change', function () {
        if (checkinInput.value && checkoutInput.value <= checkinInput.value) {
          checkoutInput.value = '';
          checkoutInput.setCustomValidity('Çıkış tarihi giriş tarihinden sonra olmalıdır.');
        } else {
          checkoutInput.setCustomValidity('');
        }
      });
    }

    /* ======================================================================
       FORM VALİDASYONU (Bootstrap 5)
       ====================================================================== */
    const forms = document.querySelectorAll('.needs-validation');
    forms.forEach(function (form) {
      form.addEventListener('submit', function (event) {
        if (!form.checkValidity()) {
          event.preventDefault();
          event.stopPropagation();
        }
        form.classList.add('was-validated');
      }, false);
    });

    /* ======================================================================
       İLETİŞİM FORMU ÖZEL
       ====================================================================== */
    const contactForm = document.getElementById('contactForm');
    if (contactForm) {
      contactForm.addEventListener('submit', function (e) {
        e.preventDefault();
        if (!contactForm.checkValidity()) {
          contactForm.classList.add('was-validated');
          return;
        }
        // Başarılı gönderim simülasyonu
        const submitBtn = contactForm.querySelector('button[type="submit"]');
        const originalText = submitBtn.innerHTML;
        submitBtn.disabled = true;
        submitBtn.innerHTML = '<i class="bi bi-check-circle"></i> Gönderildi!';
        submitBtn.classList.add('btn-success');
        submitBtn.classList.remove('btn-accent');

        setTimeout(function () {
          submitBtn.disabled = false;
          submitBtn.innerHTML = originalText;
          submitBtn.classList.remove('btn-success');
          submitBtn.classList.add('btn-accent');
          contactForm.reset();
          contactForm.classList.remove('was-validated');
        }, 3000);
      });
    }

    /* ======================================================================
       ADMIN PANEL – Resim Önizleme
       ====================================================================== */
    const imageInput = document.getElementById('oda-resim');
    const imagePreview = document.getElementById('resim-onizleme');

    if (imageInput && imagePreview) {
      imageInput.addEventListener('change', function () {
        const file = imageInput.files[0];
        if (file) {
          const reader = new FileReader();
          reader.onload = function (e) {
            imagePreview.src = e.target.result;
            imagePreview.style.display = 'block';
          };
          reader.readAsDataURL(file);
        } else {
          imagePreview.src = '';
          imagePreview.style.display = 'none';
        }
      });
    }

    /* ======================================================================
       ADMIN PANEL – Silme Onayı
       ====================================================================== */
    const deleteButtons = document.querySelectorAll('.btn-delete-confirm');
    deleteButtons.forEach(function (btn) {
      btn.addEventListener('click', function (e) {
        const message = btn.getAttribute('data-confirm') || 'Bu öğeyi silmek istediğinize emin misiniz?';
        if (!confirm(message)) {
          e.preventDefault();
        }
      });
    });

    /* ======================================================================
       GALERİ THUMBNAIL GEÇİŞİ (Oda Detay)
       ====================================================================== */
    const thumbs = document.querySelectorAll('.gallery-thumb');
    const mainImage = document.getElementById('mainGalleryImage');

    if (thumbs.length && mainImage) {
      thumbs.forEach(function (thumb) {
        thumb.addEventListener('click', function () {
          const newSrc = thumb.getAttribute('data-img-src');
          if (newSrc) {
            mainImage.src = newSrc;
          }
          thumbs.forEach(function (t) { t.classList.remove('active'); });
          thumb.classList.add('active');
        });
      });
    }

    /* ======================================================================
       SCROLL ANİMASYONU (Intersection Observer)
       ====================================================================== */
    if ('IntersectionObserver' in window) {
      const animatedElements = document.querySelectorAll('.fade-in-up, .stagger > *');
      if (animatedElements.length) {
        const observer = new IntersectionObserver(function (entries) {
          entries.forEach(function (entry) {
            if (entry.isIntersecting) {
              entry.target.style.animationPlayState = 'running';
              observer.unobserve(entry.target);
            }
          });
        }, { threshold: 0.15, rootMargin: '0px 0px -40px 0px' });

        animatedElements.forEach(function (el) {
          el.style.animationPlayState = 'paused';
          observer.observe(el);
        });
      }
    }

    /* ======================================================================
       REZERVASYON FORMU (Oda Detay)
       ====================================================================== */
    const bookingForm = document.getElementById('bookingForm');
    if (bookingForm) {
      const roomPriceEl = document.getElementById('roomPrice');
      const totalPriceEl = document.getElementById('totalPrice');
      const bookingCheckin = document.getElementById('bookingCheckin');
      const bookingCheckout = document.getElementById('bookingCheckout');

      function calculateTotal() {
        if (!roomPriceEl || !totalPriceEl || !bookingCheckin || !bookingCheckout) return;
        const pricePerNight = parseFloat(roomPriceEl.getAttribute('data-price')) || 0;
        const checkin = new Date(bookingCheckin.value);
        const checkout = new Date(bookingCheckout.value);

        if (checkin && checkout && checkout > checkin) {
          const nights = Math.round((checkout - checkin) / (1000 * 60 * 60 * 24));
          if (nights > 0) {
            const total = pricePerNight * nights;
            totalPriceEl.textContent = '₺' + total.toLocaleString('tr-TR');
            totalPriceEl.closest('.total-price-wrapper')?.classList.remove('d-none');
            return;
          }
        }
        totalPriceEl.closest('.total-price-wrapper')?.classList.add('d-none');
      }

      bookingCheckin?.addEventListener('change', calculateTotal);
      bookingCheckout?.addEventListener('change', calculateTotal);
    }

  }); // DOMContentLoaded

})(); // IIFE

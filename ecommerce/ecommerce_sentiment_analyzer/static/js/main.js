(function () {
  const csrfMeta = document.querySelector('meta[name="csrf-token"]');
  const csrfToken = csrfMeta ? csrfMeta.getAttribute('content') : '';

  // Dynamic Frequently Bought Together total
  const fbtChecks = document.querySelectorAll('.fbt-check');
  const fbtTotalEl = document.getElementById('fbtTotal');
  if (fbtChecks.length && fbtTotalEl) {
    const updateFbtTotal = () => {
      let total = 0;
      fbtChecks.forEach(cb => {
        if (cb.checked) {
          total += parseFloat(cb.dataset.price || '0');
        }
      });
      fbtTotalEl.textContent = '₹' + Math.round(total).toLocaleString('en-IN');
    };
    fbtChecks.forEach(cb => cb.addEventListener('change', updateFbtTotal));
  }

  // Compare page quick-add selector
  const quickForm = document.getElementById('compareQuickAddForm');
  const quickSelect = document.getElementById('quickCompareSelect');
  if (quickForm && quickSelect) {
    quickSelect.addEventListener('change', function () {
      if (this.value) {
        quickForm.action = this.value;
      }
    });
    quickForm.addEventListener('submit', function (e) {
      if (!quickSelect.value) {
        e.preventDefault();
        return;
      }
      quickForm.action = quickSelect.value;
    });
  }

  // Progressive AJAX helpful voting
  document.querySelectorAll('.helpful-vote-form').forEach(form => {
    form.addEventListener('submit', async function (e) {
      e.preventDefault();
      const btn = form.querySelector('.helpful-btn');
      const numEl = form.querySelector('.helpful-num');
      try {
        const res = await fetch(form.action, {
          method: 'POST',
          headers: {
            'X-Requested-With': 'XMLHttpRequest',
            'X-CSRFToken': csrfToken
          }
        });
        const payload = await res.json();
        if (res.ok && payload.ok) {
          if (numEl) numEl.textContent = payload.helpful_count;
          if (btn) btn.classList.toggle('voted', Boolean(payload.voted));
        }
      } catch (_err) {
        form.submit();
      }
    });
  });
})();

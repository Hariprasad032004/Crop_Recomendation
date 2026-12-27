/**
 * Karnataka Crop Advisor — Frontend Interactions & Dynamic Engine
 */

document.addEventListener('DOMContentLoaded', () => {
  restoreFieldInputs();
  initDistrictAutofill();
  initPresetChips();
  initRangeSliders();
  initFormSubmitFeedback();
  initResultsCalculator();
  initResultsFilterTabs();
  initRankingViews();
  initSuitabilityBars();
});

/**
 * 1. District Auto-Fill Engine
 */
function initDistrictAutofill() {
  const districtSelect = document.getElementById('district');
  const btnAutofill = document.getElementById('btnAutofill');
  const tipEl = document.getElementById('districtAutofillTip');

  if (!window.DISTRICT_PROFILES) {
    const dataEl = document.getElementById('districtProfilesData');
    if (dataEl && dataEl.textContent) {
      try {
        window.DISTRICT_PROFILES = JSON.parse(dataEl.textContent);
      } catch (e) {
        window.DISTRICT_PROFILES = {};
      }
    }
  }

  if (!districtSelect) return;

  const climates = JSON.parse(document.getElementById('seasonClimateData').textContent);
  const season = document.getElementById('season');
  function applyClimate() {
    const district = districtSelect.value;
    const local = climates[district]?.[season.value];
    const climate = local || window.DISTRICT_PROFILES[district];
    for (const field of ['avg_temp','rainfall','humidity']) {
      document.getElementById(field).value = climate[field];
    }
    tipEl.textContent = local
      ? district+' · '+season.value+' climate means from '+local.rows+' supplied records. Check against your field.'
      : 'No '+season.value+' records for '+district+'. Using district averages across seasons.';
  }
  season.addEventListener('change', applyClimate);
  function applyProfile(districtName) {
    if (!window.DISTRICT_PROFILES || !window.DISTRICT_PROFILES[districtName]) return;
    const profile = window.DISTRICT_PROFILES[districtName];

    // Helper to safely select option if exists
    const setSelect = (id, val) => {
      const el = document.getElementById(id);
      if (!el) return;
      for (let i = 0; i < el.options.length; i++) {
        if (el.options[i].value.toLowerCase() === val.toLowerCase()) {
          el.selectedIndex = i;
          return;
        }
      }
    };

    const setInput = (id, val) => {
      const el = document.getElementById(id);
      if (el) el.value = val;
    };

    if (profile.agro_zone) setSelect('agro_zone', profile.agro_zone);
    if (profile.soil_type) setSelect('soil_type', profile.soil_type);
    if (profile.water_source) setSelect('water_source', profile.water_source);

    if (profile.soil_ph !== undefined) setInput('soil_ph', profile.soil_ph);
    if (profile.nitrogen !== undefined) setInput('nitrogen', profile.nitrogen);
    if (profile.phosphorus !== undefined) setInput('phosphorus', profile.phosphorus);
    if (profile.potassium !== undefined) setInput('potassium', profile.potassium);
    if (profile.organic_carbon !== undefined) setInput('organic_carbon', profile.organic_carbon);

    applyClimate();
    if (profile.elevation !== undefined) setInput('elevation', profile.elevation);

    if (profile.irrigation_avail !== undefined) {
      setInput('irrigation_avail', profile.irrigation_avail);
      const slider = document.getElementById('irrigation_slider');
      if (slider) slider.value = profile.irrigation_avail;
      const badge = document.getElementById('irrigationValBadge');
      if (badge) badge.textContent = `${Math.round(profile.irrigation_avail)}%`;
    }

    if (tipEl) {
      tipEl.style.color = 'var(--emerald-500)';
      tipEl.style.opacity = '1';
    }
  }

  districtSelect.addEventListener('change', (e) => {
    applyProfile(e.target.value);
  });

  if (btnAutofill) {
    btnAutofill.addEventListener('click', () => {
      applyProfile(districtSelect.value);
    });
  }

  // Load initial district profile on first visit if not modified
  if (districtSelect.value && !document.getElementById('cropForm').dataset.restored) {
    applyProfile(districtSelect.value);
  }
}

/**
 * 2. Hero Preset Chips
 */
function initPresetChips() {
  const chips = document.querySelectorAll('.preset-chip');
  if (!chips.length) return;

  chips.forEach((chip) => {
    chip.addEventListener('click', () => {
      const presetDistrict = chip.getAttribute('data-preset');
      const presetSeason = chip.getAttribute('data-season');
      const presetCrop = chip.getAttribute('data-crop');

      const districtSelect = document.getElementById('district');
      const seasonSelect = document.getElementById('season');
      const cropSelect = document.getElementById('crop_type');

      if (districtSelect && presetDistrict) {
        districtSelect.value = presetDistrict;
      }
      if (seasonSelect && presetSeason) {
        seasonSelect.value = presetSeason;
      }
      if (districtSelect && presetDistrict) districtSelect.dispatchEvent(new Event('change'));
      if (cropSelect && presetCrop) {
        cropSelect.value = presetCrop;
      }

      // Smooth scroll to form
      const formSection = document.getElementById('advisor-form');
      if (formSection) {
        formSection.scrollIntoView({ behavior: 'smooth' });
      }
    });
  });
}

/**
 * 3. Range Sliders & Number Sync
 */
function initRangeSliders() {
  const irrSlider = document.getElementById('irrigation_slider');
  const irrInput = document.getElementById('irrigation_avail');
  const irrBadge = document.getElementById('irrigationValBadge');

  if (irrSlider && irrInput) {
    irrSlider.addEventListener('input', (e) => {
      irrInput.value = e.target.value;
      if (irrBadge) irrBadge.textContent = `${e.target.value}%`;
    });

    irrInput.addEventListener('input', (e) => {
      let val = parseFloat(e.target.value) || 0;
      if (val < 0) val = 0;
      if (val > 100) val = 100;
      irrSlider.value = val;
      if (irrBadge) irrBadge.textContent = `${Math.round(val)}%`;
    });
  }

  // Reset button handler
  const btnReset = document.getElementById('btnResetForm');
  if (btnReset) {
    btnReset.addEventListener('click', () => {
      const form = document.getElementById('cropForm');
      if (form) {
        form.reset();
        const districtSelect = document.getElementById('district');
        if (districtSelect) districtSelect.dispatchEvent(new Event('change'));
      }
    });
  }
}

/**
 * 4. Form Submit State & Loading Animation
 */
function initFormSubmitFeedback() {
  const form = document.getElementById('cropForm');
  const loadingOverlay = document.getElementById('loadingOverlay');
  const loadingText = document.getElementById('loadingStatusText');
  const submitBtn = document.getElementById('btnSubmitForm');

  if (!form) return;

  const messages = [
    'Matching crops to your field...',
    'Evaluating N-P-K & soil compatibility...',
    'Checking mandi prices and model estimates...',
    'Computing cultivation economics & ranking...'
  ];

  form.addEventListener('submit', (e) => {
    if (!form.checkValidity()) return;

    if (loadingOverlay) {
      loadingOverlay.classList.add('active');
      let msgIndex = 0;
      setInterval(() => {
        msgIndex = (msgIndex + 1) % messages.length;
        if (loadingText) loadingText.textContent = messages[msgIndex];
      }, 1200);
    }

    if (submitBtn) {
      submitBtn.disabled = true;
      const btnText = submitBtn.querySelector('.btn-text');
      if (btnText) btnText.textContent = 'Calculating Predictions...';
    }
  });
}

/**
 * 5. Interactive Farm Size / Acreage Calculator (Results Page)
 */
function initResultsCalculator() {
  const slider = document.getElementById('landScaleSlider');
  const input = document.getElementById('landScaleInput');
  const acreText = document.getElementById('acreEquivText');
  const cropCards = document.querySelectorAll('.crop-result-card');

  if (!slider || !input || !cropCards.length) return;

  function updateCalculations(scale) {

    // 1 ha = 2.47105 acres
    const acres = (scale * 2.47105).toFixed(2);
    if (acreText) acreText.textContent = `${acres} Acres`;

    const formatCurrency = (amount) => {
      return '₹' + amount.toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
    };

    cropCards.forEach((card) => {
      const baseProfit = parseFloat(card.getAttribute('data-net-profit')) || 0;
      const baseRevenue = parseFloat(card.getAttribute('data-gross-revenue')) || 0;
      const baseCost = parseFloat(card.getAttribute('data-cost')) || 0;

      const scaledProfit = baseProfit * scale;
      const scaledRevenue = baseRevenue * scale;
      const scaledCost = baseCost * scale;

      const profitEl = card.querySelector('.dynamic-profit');
      const unitEl = card.querySelector('.dynamic-unit');
      const revenueEl = card.querySelector('.dynamic-revenue');
      const costEl = card.querySelector('.dynamic-cost');

      if (profitEl) profitEl.textContent = formatCurrency(scaledProfit);
      if (revenueEl) revenueEl.textContent = formatCurrency(scaledRevenue);
      if (costEl) costEl.textContent = formatCurrency(scaledCost);
      for (const [selector, key] of [['.dynamic-transport', 'transport'], ['.dynamic-cultivation', 'cultivation']]) {
        const el = card.querySelector(selector);
        if (el) el.textContent = formatCurrency(Number(card.dataset[key]) * scale);
      }
      const rangeEl = card.querySelector('.dynamic-range');
      if (rangeEl) rangeEl.textContent = `${formatCurrency(Number(card.dataset.profitLow) * scale)} to ${formatCurrency(Number(card.dataset.profitHigh) * scale)}`;
      if (unitEl) {
        unitEl.textContent = `for ${scale} hectare(s) / ${card.dataset.returnPeriod}`;
      }
    });
  }

  slider.addEventListener('input', (e) => {
    input.value = e.target.value;
    input.dispatchEvent(new Event('input'));
  });

  input.addEventListener('input', (e) => {
    const val = input.valueAsNumber;
    const valid = input.value !== '' && Number.isFinite(val) && input.checkValidity();
    input.setAttribute('aria-invalid', String(!valid));
    document.getElementById('areaError').hidden = valid;
    if (!valid) return; // Keep the last valid totals while a number is being typed.
    slider.value = val;
    updateCalculations(val);
  });
  document.querySelectorAll('[data-area-step]').forEach(button => button.addEventListener('click', () => {
    const current = Number.isFinite(input.valueAsNumber) ? input.valueAsNumber : Number(slider.value);
    input.value = Math.min(Number(input.max), Math.max(Number(input.min),
      Math.round((current + Number(button.dataset.areaStep)) * 10) / 10));
    input.dispatchEvent(new Event('input'));
  }));
  updateCalculations(Number(input.value));
}

/**
 * 6. Interactive Filter Tabs (Results Page)
 */
function initResultsFilterTabs() {
  const tabs = document.querySelectorAll('.filter-tab');
  const cropCards = document.querySelectorAll('.crop-result-card');

  if (!tabs.length || !cropCards.length) return;

  tabs.forEach((tab) => {
    tab.addEventListener('click', () => {
      tabs.forEach((t) => { t.classList.remove('active'); t.setAttribute('aria-pressed', 'false'); });
      tab.setAttribute('aria-pressed', 'true');
      tab.classList.add('active');

      const filter = tab.getAttribute('data-filter');

      cropCards.forEach((card) => {
        const cropType = (card.getAttribute('data-crop-type') || '').toLowerCase();
        const bcr = parseFloat(card.getAttribute('data-bcr')) || 0;

        let visible = false;
        if (filter === 'all') {
          visible = true;
        } else if (filter === 'annual' && cropType.includes('annual')) {
          visible = true;
        } else if (filter === 'perennial' && cropType.includes('perennial')) {
          visible = true;
        } else if (filter === 'high-bcr' && bcr >= 1.5) {
          visible = true;
        }

        if (visible) {
          card.style.display = 'block';
          card.style.opacity = '1';
        } else {
          card.style.display = 'none';
          card.style.opacity = '0';
        }
      });
      const empty = document.getElementById('filterEmpty');
      if (empty) empty.hidden = Array.from(cropCards).some((card) => card.style.display !== 'none');
      document.querySelectorAll('.crop-ranking-group').forEach(group => {
        group.hidden = !Array.from(group.querySelectorAll('.crop-result-card')).some(card => card.style.display !== 'none');
      });
    });
  });
}

/**
 * 7. Animate Suitability Score Gauge Bars (Results Page)
 */
function initRankingViews() {
  const select = document.getElementById('rankingView');
  if (!select) return;
  select.addEventListener('change', () => {
    const key = { balanced: 'rankingScore', fit: 'fit', profit_desc: 'netProfit', profit_asc: 'netProfit' }[select.value];
    const direction = select.value === 'profit_asc' ? 1 : -1;
    document.querySelectorAll('.crop-ranking-group .crop-cards-container').forEach(container => {
      const cards = Array.from(container.querySelectorAll('.crop-result-card'));
      cards.sort((a, b) => direction * (Number(a.dataset[key]) - Number(b.dataset[key])) || a.dataset.crop.localeCompare(b.dataset.crop));
      cards.forEach((card, i) => {
        card.querySelector('.group-rank').textContent = i + 1;
        container.appendChild(card);
      });
    });
  });
}

function initSuitabilityBars() {
  const bars = document.querySelectorAll('.gauge-bar[data-suitability]');
  if (!bars.length) return;
  setTimeout(() => {
    bars.forEach((bar) => {
      const score = parseFloat(bar.getAttribute('data-suitability')) || 0;
      bar.style.width = `${Math.min(Math.max(score, 0), 100)}%`;
    });
  }, 150);
}

/**
 * 8. Preserve field values when revisiting or correcting a report
 */
function restoreFieldInputs() {
  const data = document.getElementById('savedFieldData');
  const form = document.getElementById('cropForm');
  if (!data || !form) return;
  const saved = JSON.parse(data.textContent);
  if (!Object.keys(saved).length) return;
  Object.entries(saved).forEach(([key, value]) => {
    const input = form.elements.namedItem(key);
    if (input) input.value = value;
  });
  form.dataset.restored = 'true';
  document.getElementById('irrigation_slider').value = saved.irrigation_avail;
  document.getElementById('irrigationValBadge').textContent = `${saved.irrigation_avail}%`;
  document.getElementById('districtAutofillTip').textContent = 'Your field inputs have been restored. Auto-fill to use district and season averages.';
}

// Restore the form after browser back navigation, including the page cache.
window.addEventListener('pageshow', () => {
  const overlay = document.getElementById('loadingOverlay');
  const button = document.getElementById('btnSubmitForm');
  if (overlay) overlay.classList.remove('active');
  if (button) {
    button.disabled = false;
    button.querySelector('.btn-text').textContent = 'Explore my crop recommendations';
  }
});

document.querySelectorAll('.farm-scenario').forEach(panel => {
  const fields = [...panel.querySelectorAll('input')];
  const out = panel.querySelector('output');
  const money = value => value.toLocaleString('en-IN', {style:'currency', currency:'INR'});
  const paise = value => Math.round((value + Number.EPSILON * value) * 100);
  function calculate() {
    const [price, qty, cost, transport] = fields.map(el => el.valueAsNumber);
    const spend = paise(cost) + paise(transport * qty);
    const revenue = paise(price * qty);
    if (fields.some(el => !el.validity.valid) || !Number.isSafeInteger(spend) || !Number.isSafeInteger(revenue)) {
      out.textContent = 'Check all four figures. Yield must be positive and prices and costs cannot be negative.';
      return;
    }
    out.textContent = 'Scenario net '+money((revenue-spend)/100)+'/ha · Break-even '+money(spend/100/qty)+'/q';
  }
  panel.querySelector('[data-yield]')?.addEventListener('click', e => {
    fields[1].value = e.currentTarget.dataset.yield;
    fields[2].value = e.currentTarget.dataset.cost;
    calculate();
  });
  panel.querySelector('[data-reset]').addEventListener('click', () => {
    fields.forEach(field => { field.value = field.defaultValue; });
    calculate();
  });
  panel.addEventListener('input',calculate);
  calculate();
});

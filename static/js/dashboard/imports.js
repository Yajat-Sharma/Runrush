// Importing runs from a CSV file or a screenshot

    let currentParsedData = null;

    function handleCsvFileSelected(input) {
      const file = input?.files[0];
      const fnEl = document.getElementById('selectedFileName');
      const errEl = document.getElementById('parseErrorAlert');
      if (file) {
        fnEl.textContent = `Selected: ${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
        fnEl.style.display = 'block';
        if (errEl) errEl.style.display = 'none';
      } else {
        if (fnEl) fnEl.style.display = 'none';
      }
    }

    async function uploadAndParseCsv() {
      const input = document.getElementById('stravaCsvInput');
      const file = input?.files[0];
      const errorEl = document.getElementById('parseErrorAlert');
      const parseBtn = document.getElementById('parseCsvBtn');

      if (!file) {
        errorEl.textContent = 'Please select a CSV file first.';
        errorEl.style.display = 'block';
        return;
      }

      const formData = new FormData();
      formData.append('file', file);

      parseBtn.disabled = true;
      parseBtn.textContent = 'Parsing...';
      errorEl.style.display = 'none';

      try {
        const csrfToken = document.querySelector('meta[name="csrf-token"]').getAttribute('content');
        const resp = await fetch('/api/parse-import', {
          method: 'POST',
          headers: { 'X-CSRFToken': csrfToken },
          body: formData
        });
        const res = await resp.json();

        parseBtn.disabled = false;
        parseBtn.textContent = 'Parse & Preview';

        if (!resp.ok || !res.success) {
          errorEl.textContent = `${res.error || 'Failed to parse file'}`;
          errorEl.style.display = 'block';
          return;
        }

        currentParsedData = res.data;
        renderImportPreview(currentParsedData);

      } catch (err) {
        parseBtn.disabled = false;
        parseBtn.textContent = 'Parse & Preview';
        errorEl.textContent = `Network/Server error: ${err.message}`;
        errorEl.style.display = 'block';
      }
    }

    function renderImportPreview(data) {
      document.getElementById('importStepUpload').style.display = 'none';
      document.getElementById('importStepPreview').style.display = 'block';
      document.getElementById('parseCsvBtn').style.display = 'none';
      document.getElementById('importBackBtn').style.display = 'inline-block';
      
      const confirmBtn = document.getElementById('confirmImportBtn');
      confirmBtn.style.display = 'inline-block';

      document.getElementById('cntTotal').textContent = data.total_rows;
      document.getElementById('cntValid').textContent = data.valid_count;
      document.getElementById('cntDup').textContent = data.duplicate_count;
      document.getElementById('cntSkipped').textContent = data.skipped_non_run_count + data.invalid_count;

      const tbody = document.getElementById('importPreviewTbody');
      tbody.innerHTML = '';

      if (data.valid_count === 0) {
        confirmBtn.disabled = true;
        confirmBtn.textContent = 'No Valid Runs to Import';
      } else {
        confirmBtn.disabled = false;
        confirmBtn.textContent = `Import ${data.valid_count} Valid Run(s)`;
      }

      data.valid_runs.forEach(r => {
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <td>${r.date}</td>
          <td>${escapeHtml(r.name)}</td>
          <td>${r.distance} km</td>
          <td>${RR_FORMAT.duration(r.time)}</td>
          <td>${RR_FORMAT.runPace(r.distance, r.time)} /km</td>
          <td><span class="badge bg-success">Ready</span></td>
        `;
        tbody.appendChild(tr);
      });

      data.duplicates.forEach(r => {
        const tr = document.createElement('tr');
        tr.className = 'table-secondary opacity-75';
        tr.innerHTML = `
          <td>${r.date}</td>
          <td>${escapeHtml(r.name)}</td>
          <td>${r.distance} km</td>
          <td>${RR_FORMAT.duration(r.time)}</td>
          <td>${RR_FORMAT.runPace(r.distance, r.time)} /km</td>
          <td><span class="badge bg-warning text-dark">Duplicate</span></td>
        `;
        tbody.appendChild(tr);
      });

      data.skipped.forEach(r => {
        const tr = document.createElement('tr');
        tr.className = 'table-dark opacity-50';
        tr.innerHTML = `
          <td>-</td>
          <td>${escapeHtml(r.name)}</td>
          <td colspan="3"><small class="text-muted">${escapeHtml(r.reason)}</small></td>
          <td><span class="badge bg-secondary">Skipped</span></td>
        `;
        tbody.appendChild(tr);
      });

      data.invalids.forEach(r => {
        const tr = document.createElement('tr');
        tr.className = 'table-danger opacity-75';
        tr.innerHTML = `
          <td>-</td>
          <td>${escapeHtml(r.name)}</td>
          <td colspan="3"><small class="text-danger">${escapeHtml(r.reason)}</small></td>
          <td><span class="badge bg-danger">Invalid</span></td>
        `;
        tbody.appendChild(tr);
      });
    }

    function escapeHtml(str) {
      if (!str) return '';
      return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
    }

    function resetImportModal() {
      document.getElementById('importStepUpload').style.display = 'block';
      document.getElementById('importStepPreview').style.display = 'none';
      document.getElementById('parseCsvBtn').style.display = 'inline-block';
      document.getElementById('importBackBtn').style.display = 'none';
      document.getElementById('confirmImportBtn').style.display = 'none';
      document.getElementById('stravaCsvInput').value = '';
      const fnEl = document.getElementById('selectedFileName');
      if (fnEl) fnEl.style.display = 'none';
      const pErr = document.getElementById('parseErrorAlert');
      if (pErr) pErr.style.display = 'none';
      const cErr = document.getElementById('importConfirmAlert');
      if (cErr) cErr.style.display = 'none';
      currentParsedData = null;
    }

    async function confirmBatchImport() {
      if (!currentParsedData || !currentParsedData.valid_runs || currentParsedData.valid_runs.length === 0) {
        return;
      }

      const confirmBtn = document.getElementById('confirmImportBtn');
      const alertEl = document.getElementById('importConfirmAlert');

      confirmBtn.disabled = true;
      confirmBtn.textContent = 'Importing...';
      alertEl.style.display = 'none';

      try {
        const csrfToken = document.querySelector('meta[name="csrf-token"]').getAttribute('content');
        const resp = await fetch('/api/confirm-import', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
          body: JSON.stringify({ runs: currentParsedData.valid_runs })
        });

        const res = await resp.json();

        if (!resp.ok || !res.success) {
          confirmBtn.disabled = false;
          confirmBtn.textContent = `Import ${currentParsedData.valid_runs.length} Valid Run(s)`;
          alertEl.textContent = `${res.error || 'Import failed'}`;
          alertEl.style.display = 'block';
          return;
        }

        alertEl.className = 'alert alert-success mt-3';
        alertEl.textContent = `${res.message || 'Import successful!'}`;
        alertEl.style.display = 'block';

        setTimeout(() => {
          window.location.reload();
        }, 1500);

      } catch (err) {
        confirmBtn.disabled = false;
        confirmBtn.textContent = `Import ${currentParsedData.valid_runs.length} Valid Run(s)`;
        alertEl.textContent = `Network/Server error: ${err.message}`;
        alertEl.style.display = 'block';
      }
    }

    let pendingImportTab = 'screenshot';

    function applyImportTab(tab) {
      const targetTab = tab || 'screenshot';
      const csvBtn = document.getElementById('csvTabBtn');
      const ssBtn = document.getElementById('screenshotTabBtn');
      const csvPane = document.getElementById('csvTabPane');
      const ssPane = document.getElementById('screenshotTabPane');
      if (!csvBtn || !ssBtn || !csvPane || !ssPane) return;

      if (targetTab === 'screenshot') {
        csvBtn.classList.remove('active');
        csvBtn.setAttribute('aria-selected', 'false');
        ssBtn.classList.add('active');
        ssBtn.setAttribute('aria-selected', 'true');

        csvPane.classList.remove('show', 'active');
        ssPane.classList.add('show', 'active');

        if (typeof resetScreenshotModal === 'function') resetScreenshotModal();
      } else {
        ssBtn.classList.remove('active');
        ssBtn.setAttribute('aria-selected', 'false');
        csvBtn.classList.add('active');
        csvBtn.setAttribute('aria-selected', 'true');

        ssPane.classList.remove('show', 'active');
        csvPane.classList.add('show', 'active');

        if (typeof resetImportModal === 'function') resetImportModal();
      }
    }

    // ── Open import modal and store target tab to initialize on show ──
    function openImportTab(tab) {
      pendingImportTab = tab || 'screenshot';
      applyImportTab(pendingImportTab);
    }

    document.addEventListener('DOMContentLoaded', () => {

      // Auto-load on initial view
      loadWeeklyGoal();

      const importModal = document.getElementById('importRunsModal');
      if (importModal) {
        importModal.addEventListener('show.bs.modal', () => {
          applyImportTab(pendingImportTab);
        });
      }

      // ── Drag & Drop Event Handlers ──
      setupDragAndDrop('csvDropZone', 'stravaCsvInput', handleCsvFileSelected);
      setupDragAndDrop('screenshotDropZone', 'screenshotInput', handleScreenshotSelected);
    });

    function setupDragAndDrop(zoneId, inputId, onFileSelected) {
      const zone = document.getElementById(zoneId);
      const input = document.getElementById(inputId);
      if (!zone || !input) return;

      ['dragenter', 'dragover'].forEach(eventName => {
        zone.addEventListener(eventName, (e) => {
          e.preventDefault();
          e.stopPropagation();
          zone.classList.add('drag-active');
        }, false);
      });

      ['dragleave', 'drop'].forEach(eventName => {
        zone.addEventListener(eventName, (e) => {
          e.preventDefault();
          e.stopPropagation();
          zone.classList.remove('drag-active');
        }, false);
      });

      zone.addEventListener('drop', (e) => {
        const dt = e.dataTransfer;
        const files = dt.files;
        if (files && files.length > 0) {
          input.files = files;
          onFileSelected(input);
        }
      }, false);
    }

    // ── Screenshot step state ──
    function ssShowStep(step) {
      // steps: 'upload' | 'loading' | 'preview' | 'error'
      ['ssStepUpload','ssStepLoading','ssStepPreview','ssStepError'].forEach(id => {
        document.getElementById(id).style.display = 'none';
      });
      document.getElementById('ssStep' + step.charAt(0).toUpperCase() + step.slice(1)).style.display = '';
    }

    function handleScreenshotSelected(input) {
      const file = input?.files[0];
      const el   = document.getElementById('ssSelectedFileName');
      const errEl = document.getElementById('ssUploadError');
      if (file) {
        el.textContent = `Selected: ${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
        el.style.display = 'block';
        if (errEl) errEl.style.display = 'none';
      } else {
        el.style.display = 'none';
      }
    }

    // Browser-local YYYY-MM-DD, so "Today" on a screenshot resolves to the user's date
    function localDateISO() {
      const d = new Date();
      return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    }

    async function uploadAndParseScreenshot() {
      const input = document.getElementById('screenshotInput');
      const file  = input?.files[0];
      const errEl = document.getElementById('ssUploadError');

      if (!file) {
        errEl.textContent = 'Please select an image file first.';
        errEl.style.display = 'block';
        return;
      }

      const parseBtn = document.getElementById('ssParseBtn');
      parseBtn.disabled = true;
      parseBtn.textContent = 'Uploading...';
      ssShowStep('loading');

      const formData = new FormData();
      formData.append('file', file);
      formData.append('client_date', localDateISO());

      try {
        const csrfToken = document.querySelector('meta[name="csrf-token"]').getAttribute('content');
        const resp = await fetch('/api/parse-screenshot', {
          method: 'POST',
          headers: { 'X-CSRFToken': csrfToken },
          body: formData
        });
        const contentType = resp.headers.get('content-type') || '';
        const res = contentType.includes('application/json')
          ? await resp.json()
          : { error: resp.status === 401
              ? 'Your session has expired. Please sign in again.'
              : `The server returned an unexpected response (${resp.status}). Please try again.` };

        parseBtn.disabled = false;
        parseBtn.textContent = 'Analyse Screenshot';

        if (!resp.ok || !res.success) {
          document.getElementById('ssErrorMsg').textContent = res.error || 'Failed to analyse screenshot.';
          ssShowStep('error');
          return;
        }

        // Populate editable preview form
        const d = res.data;
        document.getElementById('ssDistanceKm').value = d.distance_km ?? '';
        document.getElementById('ssTimeMin').value     = d.time_min    ?? '';
        document.getElementById('ssDate').value        = d.date        ?? '';
        document.getElementById('ssPace').value        = d.pace_per_km ?? '';
        document.getElementById('ssCalories').value   = d.calories     ?? '';
        document.getElementById('ssHeartRate').value  = d.average_heart_rate ?? '';
        document.getElementById('ssElevation').value  = d.elevation_gain_m   ?? '';
        document.getElementById('ssSourceApp').value  = d.source_app   ?? 'unknown';
        const metaEl = document.getElementById('ssExtractionMeta');
        const confidenceEl = document.getElementById('ssConfidenceText');
        const uncertaintyEl = document.getElementById('ssUncertaintyList');
        confidenceEl.textContent = '';
        uncertaintyEl.innerHTML = '';
        const hasConfidence = Number.isFinite(d.confidence);
        const notes = Array.isArray(d.uncertainty_notes) ? d.uncertainty_notes : [];
        if (hasConfidence || notes.length) {
          if (hasConfidence) {
            confidenceEl.textContent = `AI confidence: ${Math.round(d.confidence * 100)}%`;
          } else {
            confidenceEl.textContent = 'Some fields may be uncertain. Please review carefully.';
          }
          notes.forEach((note) => {
            const li = document.createElement('li');
            li.textContent = note;
            uncertaintyEl.appendChild(li);
          });
          metaEl.style.display = 'block';
        } else {
          metaEl.style.display = 'none';
        }

        ssShowStep('preview');
        document.getElementById('ssBackBtn').style.display    = 'inline-block';
        document.getElementById('ssParseBtn').style.display   = 'none';
        document.getElementById('ssConfirmBtn').style.display = 'inline-block';

      } catch (err) {
        parseBtn.disabled = false;
        parseBtn.textContent = 'Analyse Screenshot';
        document.getElementById('ssErrorMsg').textContent = `Network/Server error: ${err.message}`;
        ssShowStep('error');
      }
    }

    // Shown when the server finds a run with the same date, distance and time
    function showDuplicateRunWarning(alertEl, existing, importAnyway) {
      const mins = Math.floor(existing.time_min);
      const secs = String(Math.round((existing.time_min - mins) * 60)).padStart(2, '0');
      const when = new Date(existing.date + 'T00:00:00')
        .toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });

      alertEl.className = 'alert alert-warning mt-3';
      alertEl.innerHTML = '';
      const msg = document.createElement('div');
      msg.innerHTML = '<strong>Looks like you already logged this run.</strong><br>';
      msg.append(`${existing.distance_km.toFixed(2)} km in ${mins}:${secs} on ${when}. ` +
                 'Importing it again would count the distance twice.');
      const actions = document.createElement('div');
      actions.className = 'd-flex gap-2 mt-2';
      actions.innerHTML =
        `<a href="/?open=${encodeURIComponent(existing.id)}" class="btn btn-outline-dark btn-sm">View existing run</a>` +
        '<button type="button" class="btn btn-warning btn-sm">Import anyway</button>';
      actions.querySelector('button').addEventListener('click', importAnyway);
      alertEl.append(msg, actions);
      alertEl.style.display = 'block';
    }

    async function confirmScreenshotImport(allowDuplicate = false) {
      const confirmBtn = document.getElementById('ssConfirmBtn');
      const alertEl   = document.getElementById('ssConfirmError');

      const distance_km = parseFloat(document.getElementById('ssDistanceKm').value);
      const time_min    = parseFloat(document.getElementById('ssTimeMin').value);

      if (!distance_km || !time_min || distance_km <= 0 || time_min <= 0) {
        alertEl.textContent = 'Distance and Duration are required.';
        alertEl.style.display = 'block';
        return;
      }

      confirmBtn.disabled = true;
      confirmBtn.textContent = 'Importing...';
      alertEl.style.display = 'none';

      const payload = {
        distance_km,
        time_min,
        date:        document.getElementById('ssDate').value        || null,
        run_type:    document.getElementById('ssRunType').value      || 'easy',
        notes:       document.getElementById('ssNotes').value        || '',
        source_app:  document.getElementById('ssSourceApp').value   || 'unknown',
        allow_duplicate: allowDuplicate,
      };

      try {
        const csrfToken = document.querySelector('meta[name="csrf-token"]').getAttribute('content');
        const resp = await fetch('/api/confirm-screenshot-import', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
          body: JSON.stringify(payload)
        });
        const res = await resp.json();

        if (!resp.ok || !res.success) {
          confirmBtn.disabled = false;
          confirmBtn.textContent = 'Import This Run';
          if (resp.status === 409 && res.duplicate) {
            showDuplicateRunWarning(alertEl, res.existing_run, () => confirmScreenshotImport(true));
            return;
          }
          alertEl.className = 'alert alert-danger mt-3';
          alertEl.textContent = `${res.error || 'Import failed'}`;
          alertEl.style.display = 'block';
          return;
        }

        alertEl.className = 'alert alert-success mt-3';
        alertEl.textContent = `${res.message || 'Run imported!'}`;
        alertEl.style.display = 'block';

        setTimeout(() => { window.location.href = `/dashboard?open=${res.run_id}`; }, 1500);

      } catch (err) {
        confirmBtn.disabled = false;
        confirmBtn.textContent = 'Import This Run';
        alertEl.textContent = `Network/Server error: ${err.message}`;
        alertEl.style.display = 'block';
      }
    }

    function resetScreenshotModal() {
      document.getElementById('screenshotInput').value = '';
      document.getElementById('ssSelectedFileName').style.display = 'none';
      document.getElementById('ssUploadError').style.display     = 'none';
      document.getElementById('ssConfirmError').style.display    = 'none';
      document.getElementById('ssBackBtn').style.display         = 'none';
      document.getElementById('ssParseBtn').style.display        = 'inline-block';
      document.getElementById('ssParseBtn').disabled             = false;
      document.getElementById('ssParseBtn').textContent          = 'Analyse Screenshot';
      document.getElementById('ssConfirmBtn').style.display      = 'none';
      document.getElementById('ssExtractionMeta').style.display  = 'none';
      document.getElementById('ssConfidenceText').textContent    = '';
      document.getElementById('ssUncertaintyList').innerHTML     = '';
      ssShowStep('upload');
    }

    // --- WATCH PHOTO LOGIC ---
    function handleWatchPhotoSelected(input) {
      const file = input?.files[0];
      const el   = document.getElementById('wpSelectedFileName');
      const errEl = document.getElementById('wpUploadError');
      if (file) {
        el.textContent = `Selected: ${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
        el.style.display = 'block';
        if (errEl) errEl.style.display = 'none';
      } else {
        el.style.display = 'none';
      }
    }

    function wpShowStep(step) {
      ['wpStepUpload','wpStepLoading','wpStepPreview','wpStepError'].forEach(id => {
        document.getElementById(id).style.display = 'none';
      });
      document.getElementById('wpStep' + step.charAt(0).toUpperCase() + step.slice(1)).style.display = '';
    }

    async function uploadAndParseWatchPhoto() {
      let file = document.getElementById('wpTakeInput')?.files[0] || document.getElementById('wpUploadInput')?.files[0];
      const errEl = document.getElementById('wpUploadError');

      if (!file) {
        errEl.textContent = 'Please select a watch photo first.';
        errEl.style.display = 'block';
        return;
      }

      const parseBtn = document.getElementById('wpParseBtn');
      parseBtn.disabled = true;
      parseBtn.textContent = 'Uploading...';
      wpShowStep('loading');

      const formData = new FormData();
      formData.append('file', file);
      formData.append('client_date', localDateISO());

      try {
        const csrfToken = document.querySelector('meta[name="csrf-token"]').getAttribute('content');
        const resp = await fetch('/api/parse-screenshot', {
          method: 'POST',
          headers: { 'X-CSRFToken': csrfToken },
          body: formData
        });
        const res = await resp.json();

        parseBtn.disabled = false;
        parseBtn.textContent = 'Analyse Photo';

        if (!resp.ok || !res.success) {
          document.getElementById('wpErrorMsg').textContent = res.error || 'Failed to analyse watch photo.';
          wpShowStep('error');
          return;
        }

        const d = res.data;
        document.getElementById('wpDistanceKm').value = d.distance_km ?? '';
        document.getElementById('wpTimeMin').value     = d.time_min    ?? '';
        document.getElementById('wpDate').value        = d.date        ?? '';
        document.getElementById('wpPace').value        = d.pace_per_km ?? '';
        document.getElementById('wpCalories').value   = d.calories     ?? '';
        document.getElementById('wpHeartRate').value  = d.average_heart_rate ?? '';
        document.getElementById('wpElevation').value  = d.elevation_gain_m   ?? '';
        document.getElementById('wpSourceApp').value  = d.source_app   ?? 'unknown';

        wpShowStep('preview');
        document.getElementById('wpBackBtn').style.display    = 'inline-block';
        document.getElementById('wpParseBtn').style.display   = 'none';
        document.getElementById('wpConfirmBtn').style.display = 'inline-block';

      } catch (err) {
        parseBtn.disabled = false;
        parseBtn.textContent = 'Analyse Photo';
        document.getElementById('wpErrorMsg').textContent = `Network/Server error: ${err.message}`;
        wpShowStep('error');
      }
    }

    async function confirmWatchPhotoImport(allowDuplicate = false) {
      const confirmBtn = document.getElementById('wpConfirmBtn');
      const alertEl   = document.getElementById('wpConfirmError');

      const distance_km = parseFloat(document.getElementById('wpDistanceKm').value);
      const time_min    = parseFloat(document.getElementById('wpTimeMin').value);

      if (!distance_km || !time_min || distance_km <= 0 || time_min <= 0) {
        alertEl.textContent = 'Distance and Duration are required.';
        alertEl.style.display = 'block';
        return;
      }

      confirmBtn.disabled = true;
      confirmBtn.textContent = 'Importing...';
      alertEl.style.display = 'none';

      const payload = {
        distance_km,
        time_min,
        date:        document.getElementById('wpDate').value        || null,
        run_type:    document.getElementById('wpRunType').value      || 'easy',
        notes:       document.getElementById('wpNotes').value        || '',
        source_app:  document.getElementById('wpSourceApp').value   || 'unknown',
        allow_duplicate: allowDuplicate,
      };

      try {
        const csrfToken = document.querySelector('meta[name="csrf-token"]').getAttribute('content');
        const resp = await fetch('/api/confirm-screenshot-import', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
          body: JSON.stringify(payload)
        });
        const res = await resp.json();

        if (!resp.ok || !res.success) {
          confirmBtn.disabled = false;
          confirmBtn.textContent = 'Import This Run';
          if (resp.status === 409 && res.duplicate) {
            showDuplicateRunWarning(alertEl, res.existing_run, () => confirmWatchPhotoImport(true));
            return;
          }
          alertEl.className = 'alert alert-danger mt-3';
          alertEl.textContent = `${res.error || 'Import failed'}`;
          alertEl.style.display = 'block';
          return;
        }

        alertEl.className = 'alert alert-success mt-3';
        alertEl.textContent = `${res.message || 'Run imported!'}`;
        alertEl.style.display = 'block';

        setTimeout(() => { window.location.href = `/dashboard?open=${res.run_id}`; }, 1500);

      } catch (err) {
        confirmBtn.disabled = false;
        confirmBtn.textContent = 'Import This Run';
        alertEl.textContent = `Network/Server error: ${err.message}`;
        alertEl.style.display = 'block';
      }
    }

    function resetWatchPhotoModal() {
      document.getElementById('wpTakeInput').value = '';
      document.getElementById('wpUploadInput').value = '';
      document.getElementById('wpSelectedFileName').style.display = 'none';
      document.getElementById('wpUploadError').style.display     = 'none';
      document.getElementById('wpConfirmError').style.display    = 'none';
      document.getElementById('wpBackBtn').style.display         = 'none';
      document.getElementById('wpParseBtn').style.display        = 'inline-block';
      document.getElementById('wpParseBtn').disabled             = false;
      document.getElementById('wpParseBtn').textContent          = 'Analyse Photo';
      document.getElementById('wpConfirmBtn').style.display      = 'none';
      wpShowStep('upload');
    }

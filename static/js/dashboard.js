function adminDashboard(initialPayload, isReadOnly) {
  return {
    tab: 'live',
    sidebarOpen: false,
    isReadOnly: !!isReadOnly,
    results: initialPayload,
    wsConnected: false,
    connectionMode: 'Connecting...',
    liveClock: '',
    toast: { show: false, message: '', type: 'info' },

    // Data lists for management tabs
    candidatesAdmin: [],
    voters: [],
    voterQuery: '',
    voterLocationFilter: '',
    voterStatusFilter: '',
    auditLogs: [],
    auditQuery: '',
    auditActionFilter: '',
    backups: [],
    loadingAction: false,

    // Modals & forms
    candModal: {
      open: false,
      editId: null,
      full_name: '',
      party: '',
      bio: '',
      color: '#2563EB',
      position: 0,
      is_active: true,
      photoFile: null,
      previewUrl: '',
      removePhoto: false,
    },
    candInline: {
      full_name: '',
      party: '',
      bio: '',
      color: '#2563EB',
      photoFile: null,
      previewUrl: '',
    },
    candDeleteModal: { open: false, id: null, name: '', votes_count: 0 },

    voterModal: { open: false, full_name: '', location_id: '', phone: '', pin: '' },
    voterInline: { full_name: '', location_id: '', pin: '' },
    pinRevealModal: { open: false, voter_id: '', full_name: '', pin: '' },
    importModal: { open: false, file: null, result: null },

    locInline: { name: '', region: '' },
    locModal: {
      open: false,
      editId: null,
      name: '',
      region: '',
      latitude: '',
      longitude: '',
      status: 'ACTIVE',
    },

    closeConfirmStep: 0, // 0=closed, 1=first confirm, 2=final confirm
    electionForm: {
      name: initialPayload.election.name,
      start_at: '',
      end_at: '',
      allow_self_registration: initialPayload.election.allow_self_registration,
      show_public_results: initialPayload.election.show_public_results,
    },

    // Charts & Map instances (kept non-reactive via private vars)
    _donutChart: null,
    _barChart: null,
    _lineChart: null,
    _map: null,
    _mapLayer: null,
    _ws: null,
    _pollTimer: null,

    init() {
      this.syncElectionFormFromResults(this.results);
      const firstLoc = (this.results.locations || [])[0];
      if (firstLoc) this.voterInline.location_id = firstLoc.id;
      this.updateLiveClock();
      setInterval(() => this.updateLiveClock(), 1000);

      this.$nextTick(() => {
        this.initCharts();
        this.initMap();
        this.updateVisuals();
        setTimeout(() => {
          if (this._map) {
            this._map.invalidateSize(true);
            this.updateMapMarkers(true);
          }
        }, 250);
      });

      this.connectWebSocket();
      window.addEventListener('theme-changed', () => this.updateVisuals());
    },

    showToast(message, type = 'success') {
      this.toast = { show: true, message, type };
      setTimeout(() => { this.toast.show = false; }, 4500);
    },

    updateLiveClock() {
      const now = new Date();
      this.liveClock = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    },

    syncElectionFormFromResults(res) {
      if (!res || !res.election) return;
      this.electionForm.name = res.election.name;
      this.electionForm.start_at = this.toLocalInputDatetime(res.election.start_at);
      this.electionForm.end_at = this.toLocalInputDatetime(res.election.end_at);
      this.electionForm.allow_self_registration = !!res.election.allow_self_registration;
      this.electionForm.show_public_results = !!res.election.show_public_results;
    },

    toLocalInputDatetime(iso) {
      if (!iso) return '';
      const d = new Date(iso);
      if (isNaN(d.getTime())) return '';
      const pad = (n) => String(n).padStart(2, '0');
      return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
    },

    // ==================== REAL-TIME WS + 2s POLLING FALLBACK ====================
    connectWebSocket() {
      const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
      const wsUrl = `${proto}://${window.location.host}/ws/results/`;
      try {
        this._ws = new WebSocket(wsUrl);
        this._ws.onopen = () => {
          this.wsConnected = true;
          this.connectionMode = 'WebSocket';
          if (this._pollTimer) {
            clearInterval(this._pollTimer);
            this._pollTimer = null;
          }
        };
        this._ws.onmessage = (evt) => {
          try {
            const msg = JSON.parse(evt.data);
            if (msg.type === 'results_update' && msg.data) {
              this.applyResults(msg.data);
            }
          } catch (e) {}
        };
        this._ws.onclose = () => {
          this.wsConnected = false;
          this.startPollingFallback();
        };
        this._ws.onerror = () => {
          this.wsConnected = false;
          this.startPollingFallback();
        };
      } catch (e) {
        this.startPollingFallback();
      }
    },

    startPollingFallback() {
      this.connectionMode = 'Polling (2s)';
      if (this._pollTimer) return;
      this.fetchResults();
      this._pollTimer = setInterval(() => this.fetchResults(), 2000);
    },

    async fetchResults() {
      try {
        const resp = await fetch('/api/admin/results');
        if (resp.ok) {
          const data = await resp.json();
          this.applyResults(data);
        }
      } catch (e) {}
    },

    applyResults(data) {
      this.results = data;
      this.$nextTick(() => this.updateVisuals());
    },

    currentTabLabel() {
      const map = {
        live: 'Natiijada Live',
        candidates: 'Musharaxiinta',
        voters: 'Codeeyayaasha',
        locations: 'Goobaha',
        control: 'Xakamaynta',
        reports: 'Warbixin',
      };
      return map[this.tab] || 'Dashboard';
    },

    setSidebarOpen(open) {
      this.sidebarOpen = !!open;
      document.body.style.overflow = this.sidebarOpen ? 'hidden' : '';
    },

    switchTab(name) {
      this.tab = name;
      this.setSidebarOpen(false);
      window.scrollTo({ top: 0, behavior: 'smooth' });
      this.$nextTick(() => {
        if (name === 'live') {
          this.initCharts();
          this.updateVisuals();
          setTimeout(() => {
            if (this._donutChart) this._donutChart.resize();
            if (this._barChart) this._barChart.resize();
            if (this._lineChart) this._lineChart.resize();
            this.initMap();
            if (this._map) {
              this._map.invalidateSize(true);
              this.updateMapMarkers(true);
            }
          }, 150);
        } else if (name === 'candidates') {
          this.loadCandidatesAdmin();
        } else if (name === 'voters') {
          this.loadVoters();
        } else if (name === 'control') {
          this.syncElectionFormFromResults(this.results);
        } else if (name === 'reports') {
          this.loadAuditLogs();
          this.loadBackups();
        }
      });
    },

    // ==================== CHARTS & LEAFLET MAP ====================
    initCharts() {
      const centerTextPlugin = {
        id: 'centerTotalText',
        afterDraw: (chart) => {
          if (chart.config.type !== 'doughnut') return;
          const { ctx, chartArea } = chart;
          if (!chartArea) return;
          const total = this.results?.kpis?.votes_cast ?? 0;
          ctx.save();
          const cx = (chartArea.left + chartArea.right) / 2;
          const cy = (chartArea.top + chartArea.bottom) / 2;
          ctx.font = '800 24px Inter, sans-serif';
          ctx.fillStyle = document.documentElement.classList.contains('dark') ? '#f1f5f9' : '#0f172a';
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillText(String(total), cx, cy);
          ctx.restore();
        },
      };

      const donutEl = document.getElementById('donutChart');
      if (donutEl && !this._donutChart) {
        this._donutChart = new Chart(donutEl, {
          type: 'doughnut',
          data: { labels: [], datasets: [{ data: [], backgroundColor: [], borderWidth: 2 }] },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            cutout: '62%',
            plugins: {
              legend: { position: 'bottom' },
              tooltip: {
                callbacks: {
                  label: (ctx) => {
                    const total = this.results?.kpis?.votes_cast ?? 0;
                    const val = ctx.parsed || 0;
                    const pct = total > 0 ? ((val / total) * 100).toFixed(1) : '0.0';
                    return ` ${ctx.label}: ${val} cod (${pct}%)`;
                  },
                },
              },
            },
          },
          plugins: [centerTextPlugin],
        });
      }

      const barEl = document.getElementById('barChart');
      if (barEl && !this._barChart) {
        this._barChart = new Chart(barEl, {
          type: 'bar',
          data: { labels: [], datasets: [{ label: 'Codadka', data: [], backgroundColor: [], borderRadius: 8 }] },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
              legend: { display: false },
              tooltip: {
                callbacks: {
                  label: (ctx) => {
                    const total = this.results?.kpis?.votes_cast ?? 0;
                    const val = ctx.parsed.y || 0;
                    const pct = total > 0 ? ((val / total) * 100).toFixed(1) : '0.0';
                    return ` ${val} cod (${pct}%)`;
                  },
                },
              },
            },
            scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
          },
        });
      }

      const lineEl = document.getElementById('lineChart');
      if (lineEl && !this._lineChart) {
        this._lineChart = new Chart(lineEl, {
          type: 'line',
          data: {
            labels: [],
            datasets: [{
              label: 'Codadka Guud',
              data: [],
              borderColor: '#2563EB',
              backgroundColor: 'rgba(37, 99, 235, 0.14)',
              fill: true,
              tension: 0.25,
            }],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { display: false } },
            scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
          },
        });
      }
    },

    initMap() {
      const mapEl = document.getElementById('locationsMap');
      if (!mapEl || typeof L === 'undefined') return;
      if (this._map) {
        this._map.invalidateSize(true);
        return;
      }
      this._map = L.map(mapEl, {
        scrollWheelZoom: true,
        zoomControl: true,
      }).setView([5.5, 45.8], 6);

      L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom: 18,
        attribution: '&copy; OpenStreetMap',
      }).addTo(this._map);

      this._mapLayer = L.layerGroup().addTo(this._map);
      this.updateMapMarkers(true);
      setTimeout(() => {
        if (this._map) this._map.invalidateSize(true);
      }, 250);
    },

    updateMapMarkers(shouldFitBounds = false) {
      if (!this._map || !this._mapLayer) return;
      this._mapLayer.clearLayers();
      const locs = this.results.locations || [];
      const maxVotes = Math.max(1, ...locs.map((l) => l.votes));
      const bounds = [];

      locs.forEach((loc) => {
        const lat = parseFloat(loc.latitude);
        const lng = parseFloat(loc.longitude);
        if (isNaN(lat) || isNaN(lng)) return;
        bounds.push([lat, lng]);

        const intensity = loc.votes / maxVotes;
        const radius = 14 + intensity * 24;
        const color = loc.status === 'ACTIVE' ? '#10B981' : (loc.status === 'SUSPENDED' ? '#F59E0B' : '#EF4444');
        const fillColor = loc.status === 'ACTIVE' ? '#2563EB' : color;

        const circle = L.circleMarker([lat, lng], {
          radius,
          color,
          fillColor,
          fillOpacity: 0.5,
          weight: 3,
        });

        circle.bindTooltip(
          `<div style="font-weight:700;font-size:12px;">${loc.name}: ${loc.votes} cod</div>`,
          { permanent: true, direction: 'top', offset: [0, -radius + 2] }
        );

        circle.bindPopup(
          `<div style="min-width:170px;line-height:1.5;">` +
          `<div style="font-weight:800;font-size:14px;">${loc.name}</div>` +
          `<div style="font-size:12px;color:#64748b;">${loc.region}</div>` +
          `<hr style="margin:6px 0;border-color:#e2e8f0;">` +
          `<div>Xaalad: <b>${loc.status}</b></div>` +
          `<div>Codadka: <b>${loc.votes}</b></div>` +
          `<div>Diiwaangashan: <b>${loc.registered_voters}</b></div>` +
          `<div>Turnout: <b>${loc.turnout_pct}%</b></div>` +
          `</div>`
        );

        circle.addTo(this._mapLayer);
      });

      if (shouldFitBounds && bounds.length > 0) {
        if (bounds.length === 1) {
          this._map.setView(bounds[0], 10);
        } else {
          this._map.fitBounds(bounds, { padding: [55, 55], maxZoom: 7 });
        }
      }
    },

    updateVisuals() {
      const cands = this.results.candidates || [];
      const labels = cands.map((c) => c.full_name);
      const votes = cands.map((c) => c.votes);
      const colors = cands.map((c) => c.color || '#2563EB');

      const textColor = document.documentElement.classList.contains('dark') ? '#cbd5e1' : '#334155';
      const gridColor = document.documentElement.classList.contains('dark') ? 'rgba(148,163,184,0.15)' : 'rgba(15,23,42,0.08)';

      if (this._donutChart) {
        const donutLabels = cands.map((c) => `${c.full_name} (${c.percentage.toFixed(1)}%)`);
        this._donutChart.data.labels = donutLabels;
        this._donutChart.data.datasets[0].data = votes;
        this._donutChart.data.datasets[0].backgroundColor = colors;
        this._donutChart.options.plugins.legend.labels.color = textColor;
        this._donutChart.update('none');
      }

      if (this._barChart) {
        this._barChart.data.labels = labels;
        this._barChart.data.datasets[0].data = votes;
        this._barChart.data.datasets[0].backgroundColor = colors;
        this._barChart.options.scales.x.ticks.color = textColor;
        this._barChart.options.scales.y.ticks.color = textColor;
        this._barChart.options.scales.y.grid.color = gridColor;
        this._barChart.update('none');
      }

      const timeline = this.results.timeline || [];
      if (this._lineChart) {
        this._lineChart.data.labels = timeline.map((t) => t.time);
        this._lineChart.data.datasets[0].data = timeline.map((t) => t.cumulative);
        this._lineChart.options.scales.x.ticks.color = textColor;
        this._lineChart.options.scales.y.ticks.color = textColor;
        this._lineChart.options.scales.y.grid.color = gridColor;
        this._lineChart.update('none');
      }

      this.updateMapMarkers(false);
    },

    // ==================== CANDIDATES CRUD ====================
    async loadCandidatesAdmin() {
      const resp = await fetch('/api/admin/candidates');
      if (resp.ok) {
        const data = await resp.json();
        this.candidatesAdmin = data.candidates || [];
      }
    },

    openCandCreate() {
      this.candModal = {
        open: true,
        editId: null,
        full_name: '',
        party: '',
        bio: '',
        color: '#2563EB',
        position: this.candidatesAdmin.length + 1,
        is_active: true,
        photoFile: null,
        previewUrl: '',
        removePhoto: false,
      };
    },

    openCandEdit(c) {
      this.candModal = {
        open: true,
        editId: c.id,
        full_name: c.full_name,
        party: c.party,
        bio: c.bio || '',
        color: c.color || '#2563EB',
        position: c.position || 0,
        is_active: c.is_active !== false,
        photoFile: null,
        previewUrl: c.photo_url || '',
        removePhoto: false,
      };
    },

    compressImageToSquare400(file) {
      return new Promise((resolve) => {
        if (!file || !file.type.startsWith('image/')) {
          resolve(file);
          return;
        }
        const img = new Image();
        const objectUrl = URL.createObjectURL(file);
        img.onload = () => {
          URL.revokeObjectURL(objectUrl);
          const size = 400;
          const canvas = document.createElement('canvas');
          canvas.width = size;
          canvas.height = size;
          const ctx = canvas.getContext('2d');
          const minSide = Math.min(img.width, img.height);
          const sx = (img.width - minSide) / 2;
          const sy = (img.height - minSide) / 2;
          ctx.drawImage(img, sx, sy, minSide, minSide, 0, 0, size, size);
          canvas.toBlob(
            (blob) => {
              if (!blob) {
                resolve(file);
                return;
              }
              const baseName = (file.name || 'candidate').replace(/\.[^.]+$/, '');
              resolve(new File([blob], `${baseName}.jpg`, { type: 'image/jpeg' }));
            },
            'image/jpeg',
            0.82
          );
        };
        img.onerror = () => {
          URL.revokeObjectURL(objectUrl);
          resolve(file);
        };
        img.src = objectUrl;
      });
    },

    async onCandPhotoSelected(e) {
      const file = e.target.files[0];
      if (!file) return;
      this.candModal.removePhoto = false;
      this.candModal.previewUrl = URL.createObjectURL(file);
      this.candModal.photoFile = await this.compressImageToSquare400(file);
    },

    clearCandPhoto() {
      this.candModal.photoFile = null;
      this.candModal.previewUrl = '';
      this.candModal.removePhoto = true;
    },

    async onCandInlinePhotoSelected(e) {
      const file = e.target.files[0];
      if (!file) return;
      this.candInline.previewUrl = URL.createObjectURL(file);
      this.candInline.photoFile = await this.compressImageToSquare400(file);
    },

    async saveCandidateInline() {
      if (this.loadingAction) return;
      if (!this.candInline.full_name.trim() || !this.candInline.party.trim()) {
        this.showToast('Magaca iyo xisbiga musharaxa waa qasab.', 'error');
        return;
      }
      this.loadingAction = true;
      try {
        const fd = new FormData();
        fd.append('full_name', this.candInline.full_name.trim());
        fd.append('party', this.candInline.party.trim());
        fd.append('bio', (this.candInline.bio || '').trim());
        fd.append('color', this.candInline.color || '#2563EB');
        fd.append('position', this.candidatesAdmin.length + 1);
        fd.append('is_active', 'true');
        if (this.candInline.photoFile) fd.append('photo', this.candInline.photoFile);

        const resp = await fetch('/api/admin/candidates', {
          method: 'POST',
          headers: { 'X-CSRFToken': getCsrfToken() },
          body: fd,
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          this.showToast(data.error || data.detail || 'Khalad ayaa dhacay.', 'error');
          return;
        }
        this.candInline = { full_name: '', party: '', bio: '', color: '#2563EB', photoFile: null, previewUrl: '' };
        const fileInput = document.getElementById('inlineCandPhotoInput');
        if (fileInput) fileInput.value = '';
        this.showToast('Musharax cusub waa la daray.');
        await Promise.all([this.loadCandidatesAdmin(), this.fetchResults()]);
      } finally {
        this.loadingAction = false;
      }
    },

    async saveCandidate() {
      if (this.loadingAction) return;
      this.loadingAction = true;
      try {
        const fd = new FormData();
        fd.append('full_name', this.candModal.full_name);
        fd.append('party', this.candModal.party);
        fd.append('bio', this.candModal.bio);
        fd.append('color', this.candModal.color);
        fd.append('position', this.candModal.position);
        fd.append('is_active', this.candModal.is_active ? 'true' : 'false');
        if (this.candModal.removePhoto) fd.append('remove_photo', 'true');
        if (this.candModal.photoFile) fd.append('photo', this.candModal.photoFile);

        const isEdit = !!this.candModal.editId;
        const url = isEdit ? `/api/admin/candidates/${this.candModal.editId}` : '/api/admin/candidates';
        const resp = await fetch(url, {
          method: isEdit ? 'PATCH' : 'POST',
          headers: { 'X-CSRFToken': getCsrfToken() },
          body: fd,
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          this.showToast(data.error || data.detail || 'Khalad ayaa dhacay.', 'error');
          return;
        }
        this.candModal.open = false;
        this.showToast(isEdit ? 'Musharaxa waa la cusboonaysiiyay.' : 'Musharax cusub waa la daray.');
        await Promise.all([this.loadCandidatesAdmin(), this.fetchResults()]);
      } finally {
        this.loadingAction = false;
      }
    },

    confirmCandDelete(c) {
      this.candDeleteModal = {
        open: true,
        id: c.id,
        name: c.full_name,
        votes_count: c.votes_count ?? c.votes ?? 0,
      };
    },

    async deleteCandidate() {
      this.loadingAction = true;
      try {
        const resp = await fetch(`/api/admin/candidates/${this.candDeleteModal.id}`, {
          method: 'DELETE',
          headers: { 'X-CSRFToken': getCsrfToken() },
        });
        if (resp.ok) {
          this.candDeleteModal.open = false;
          this.showToast('Musharaxa waa la tirtiray.');
          await this.loadCandidatesAdmin();
          await this.fetchResults();
        }
      } finally {
        this.loadingAction = false;
      }
    },

    // ==================== VOTERS MANAGEMENT ====================
    async loadVoters() {
      const params = new URLSearchParams();
      if (this.voterQuery) params.set('q', this.voterQuery);
      if (this.voterLocationFilter) params.set('location_id', this.voterLocationFilter);
      if (this.voterStatusFilter) params.set('status', this.voterStatusFilter);
      const resp = await fetch(`/api/admin/voters?${params.toString()}`);
      if (resp.ok) {
        const data = await resp.json();
        this.voters = data.voters || [];
      }
    },

    openVoterCreate() {
      const firstLoc = (this.results.locations || [])[0];
      this.voterModal = {
        open: true,
        full_name: '',
        location_id: firstLoc ? firstLoc.id : '',
        phone: '',
        pin: '',
      };
    },

    async createVoterInline() {
      if (!this.voterInline.full_name.trim()) {
        this.showToast('Magaca codeeyaha waa qasab.', 'error');
        return;
      }
      const locId = this.voterInline.location_id || (this.results.locations?.[0]?.id ?? '');
      if (!locId) {
        this.showToast('Fadlan dooro goob.', 'error');
        return;
      }
      this.loadingAction = true;
      try {
        const resp = await fetch('/api/admin/voters', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
          body: JSON.stringify({
            full_name: this.voterInline.full_name.trim(),
            location_id: locId,
            pin: (this.voterInline.pin || '').trim(),
          }),
        });
        const data = await resp.json();
        if (!resp.ok) {
          this.showToast(data.error || 'Codeeyaha lama samayn karin.', 'error');
          return;
        }
        this.voterInline.full_name = '';
        this.voterInline.pin = '';
        this.pinRevealModal = {
          open: true,
          voter_id: data.voter.voter_id,
          full_name: data.voter.full_name,
          pin: data.plain_pin,
        };
        await this.loadVoters();
        await this.fetchResults();
      } finally {
        this.loadingAction = false;
      }
    },

    async createVoter() {
      this.loadingAction = true;
      try {
        const resp = await fetch('/api/admin/voters', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
          body: JSON.stringify(this.voterModal),
        });
        const data = await resp.json();
        if (!resp.ok) {
          this.showToast(data.error || 'Codeeyaha lama samayn karin.', 'error');
          return;
        }
        this.voterModal.open = false;
        this.pinRevealModal = {
          open: true,
          voter_id: data.voter.voter_id,
          full_name: data.voter.full_name,
          pin: data.plain_pin,
        };
        await this.loadVoters();
        await this.fetchResults();
      } finally {
        this.loadingAction = false;
      }
    },

    async resetVoterPin(v) {
      const resp = await fetch(`/api/admin/voters/${v.id}/reset-pin`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
        body: JSON.stringify({}),
      });
      const data = await resp.json();
      if (resp.ok) {
        this.pinRevealModal = {
          open: true,
          voter_id: v.voter_id,
          full_name: v.full_name,
          pin: data.plain_pin,
        };
      }
    },

    async toggleVoterBlock(v) {
      const resp = await fetch(`/api/admin/voters/${v.id}/toggle-block`, {
        method: 'POST',
        headers: { 'X-CSRFToken': getCsrfToken() },
      });
      if (resp.ok) {
        this.showToast(v.is_blocked ? 'Codeeyaha waa la furay.' : 'Codeeyaha waa la xannibay.');
        await this.loadVoters();
        await this.fetchResults();
      }
    },

    async deleteVoter(v) {
      if (!confirm(`Ma hubtaa inaad tirtirto ${v.voter_id} (${v.full_name})?`)) return;
      const resp = await fetch(`/api/admin/voters/${v.id}`, {
        method: 'DELETE',
        headers: { 'X-CSRFToken': getCsrfToken() },
      });
      if (resp.ok) {
        this.showToast('Codeeyaha waa la tirtiray.');
        await this.loadVoters();
        await this.fetchResults();
      }
    },

    async importVoters() {
      if (!this.importModal.file) return;
      this.loadingAction = true;
      try {
        const fd = new FormData();
        fd.append('file', this.importModal.file);
        const resp = await fetch('/api/admin/voters/import', {
          method: 'POST',
          headers: { 'X-CSRFToken': getCsrfToken() },
          body: fd,
        });
        const data = await resp.json();
        if (!resp.ok) {
          this.showToast(data.error || 'Import-ku wuu fashilmay.', 'error');
          return;
        }
        this.importModal.result = data;
        this.showToast(`${data.imported_count} codeeye ayaa la soo geliyay.`);
        await this.loadVoters();
        await this.fetchResults();
      } finally {
        this.loadingAction = false;
      }
    },

    downloadImportedCsv() {
      if (!this.importModal.result?.credentials_csv) return;
      const blob = new Blob([this.importModal.result.credentials_csv], { type: 'text/csv;charset=utf-8;' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'codeeyayaasha_id_pin.csv';
      a.click();
      URL.revokeObjectURL(url);
    },

    // ==================== LOCATIONS CRUD ====================
    openLocCreate() {
      this.locModal = { open: true, editId: null, name: '', region: '', latitude: '', longitude: '', status: 'ACTIVE' };
    },

    openLocEdit(loc) {
      this.locModal = {
        open: true,
        editId: loc.id,
        name: loc.name,
        region: loc.region,
        latitude: loc.latitude ?? '',
        longitude: loc.longitude ?? '',
        status: loc.status,
      };
    },

    async createLocationInline() {
      if (!this.locInline.name.trim()) {
        this.showToast('Magaca goobta waa qasab.', 'error');
        return;
      }
      this.loadingAction = true;
      try {
        const resp = await fetch('/api/admin/locations', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
          body: JSON.stringify({
            name: this.locInline.name.trim(),
            region: this.locInline.region.trim() || this.locInline.name.trim(),
            status: 'ACTIVE',
          }),
        });
        const data = await resp.json();
        if (!resp.ok) {
          this.showToast(data.error || 'Goobta lama kaydin karin.', 'error');
          return;
        }
        this.locInline = { name: '', region: '' };
        this.showToast('Goob cusub waa la daray.');
        await this.fetchResults();
      } finally {
        this.loadingAction = false;
      }
    },

    async toggleSelfRegistration() {
      this.electionForm.allow_self_registration = !this.electionForm.allow_self_registration;
      await this.saveElectionSettings();
    },

    async copyResultsCsv() {
      const cands = this.results.candidates || [];
      const lines = ['Musharax,Xisbi,Codad,Boqolkiiba'];
      cands.forEach((c) => {
        const name = `"${String(c.full_name || '').replace(/"/g, '""')}"`;
        const party = `"${String(c.party || '').replace(/"/g, '""')}"`;
        lines.push(`${name},${party},${c.votes},${c.percentage}%`);
      });
      const csvText = lines.join('\n');
      try {
        await navigator.clipboard.writeText(csvText);
        this.showToast('CSV waa la koobiyeeyay (Clipboard).');
      } catch (e) {
        const ta = document.createElement('textarea');
        ta.value = csvText;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        document.body.removeChild(ta);
        this.showToast('CSV waa la koobiyeeyay.');
      }
    },

    timelineRangeLabel() {
      const tl = this.results.timeline || [];
      if (!tl.length) return 'Wali cod lama diiwaangelin';
      const first = tl[0];
      const d = first.iso ? new Date(first.iso) : null;
      if (d && !isNaN(d.getTime())) {
        return `${d.toLocaleString([], { month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit' })} → hadda`;
      }
      return `${first.time} → hadda`;
    },

    async saveLocation() {
      this.loadingAction = true;
      try {
        const isEdit = !!this.locModal.editId;
        const url = isEdit ? `/api/admin/locations/${this.locModal.editId}` : '/api/admin/locations';
        const resp = await fetch(url, {
          method: isEdit ? 'PATCH' : 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
          body: JSON.stringify(this.locModal),
        });
        const data = await resp.json();
        if (!resp.ok) {
          this.showToast(data.error || 'Goobta lama kaydin karin.', 'error');
          return;
        }
        this.locModal.open = false;
        this.showToast(isEdit ? 'Goobta waa la cusboonaysiiyay.' : 'Goob cusub waa la daray.');
        await this.fetchResults();
      } finally {
        this.loadingAction = false;
      }
    },

    async setLocationStatus(loc, newStatus) {
      const resp = await fetch(`/api/admin/locations/${loc.id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
        body: JSON.stringify({ status: newStatus }),
      });
      if (resp.ok) {
        this.showToast(`Xaaladda ${loc.name} waxaa laga dhigay ${newStatus}.`);
        await this.fetchResults();
      }
    },

    async deleteLocation(loc) {
      const resp = await fetch(`/api/admin/locations/${loc.id}`, {
        method: 'DELETE',
        headers: { 'X-CSRFToken': getCsrfToken() },
      });
      const data = await resp.json();
      if (!resp.ok) {
        this.showToast(data.error || 'Goobta lama tirtiri karo.', 'error');
        return;
      }
      this.showToast('Goobta waa la tirtiray.');
      await this.fetchResults();
    },

    // ==================== ELECTION CONTROL ====================
    async electionAction(actionName) {
      const resp = await fetch(`/api/admin/election/${actionName}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
        body: JSON.stringify({}),
      });
      const data = await resp.json();
      if (!resp.ok) {
        this.showToast(data.error || 'Ficilku wuu fashilmay.', 'error');
        return;
      }
      this.closeConfirmStep = 0;
      this.applyResults(data.results);
      this.showToast('Xaaladda doorashada waa la cusboonaysiiyay.');
    },

    async saveElectionSettings() {
      this.loadingAction = true;
      try {
        const resp = await fetch('/api/admin/election/settings', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() },
          body: JSON.stringify(this.electionForm),
        });
        const data = await resp.json();
        if (!resp.ok) {
          this.showToast(data.error || 'Dejinta lama kaydin karin.', 'error');
          return;
        }
        this.applyResults(data.results);
        this.showToast('Dejinta doorashada waa la kaydiyay.');
      } finally {
        this.loadingAction = false;
      }
    },

    async markNotificationsRead() {
      const resp = await fetch('/api/admin/notifications/read', {
        method: 'POST',
        headers: { 'X-CSRFToken': getCsrfToken() },
      });
      if (resp.ok) {
        await this.fetchResults();
      }
    },

    // ==================== REPORTS, BACKUPS & AUDIT LOG ====================
    async loadAuditLogs() {
      const params = new URLSearchParams();
      if (this.auditQuery) params.set('q', this.auditQuery);
      if (this.auditActionFilter) params.set('action', this.auditActionFilter);
      const resp = await fetch(`/api/admin/audit-logs?${params.toString()}`);
      if (resp.ok) {
        const data = await resp.json();
        this.auditLogs = data.logs || [];
      }
    },

    async loadBackups() {
      const resp = await fetch('/api/admin/backups');
      if (resp.ok) {
        const data = await resp.json();
        this.backups = data.backups || [];
      }
    },

    async runManualBackup() {
      this.loadingAction = true;
      try {
        const resp = await fetch('/api/admin/backups', {
          method: 'POST',
          headers: { 'X-CSRFToken': getCsrfToken() },
        });
        const data = await resp.json();
        if (!resp.ok) {
          this.showToast(data.error || 'Backup-ka wuu fashilmay.', 'error');
          return;
        }
        this.showToast('Backup cusub waa la sameeyay.');
        await this.loadBackups();
      } finally {
        this.loadingAction = false;
      }
    },
  };
}

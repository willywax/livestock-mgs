import axios from 'axios';

const API_URL = process.env.REACT_APP_BACKEND_URL;

const api = axios.create({
  baseURL: `${API_URL}/api`,
  headers: {
    'Content-Type': 'application/json',
  },
});

// Add token to requests
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// Handle auth errors
api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      localStorage.removeItem('token');
      localStorage.removeItem('user');
      window.location.href = '/login';
    }
    return Promise.reject(error);
  }
);

// Auth
export const login = (phone, password) => api.post('/auth/login', { phone, password });
export const getMe = () => api.get('/auth/me');

// Users
export const getUsers = () => api.get('/users');
export const createUser = (data) => api.post('/users', data);
export const updateUser = (id, data) => api.put(`/users/${id}`, data);
export const deleteUser = (id) => api.delete(`/users/${id}`);

// Locations
export const getLocations = () => api.get('/locations');
export const getLocation = (id) => api.get(`/locations/${id}`);
export const createLocation = (data) => api.post('/locations', data);
export const updateLocation = (id, data) => api.put(`/locations/${id}`, data);

// Import/Export Templates
export const downloadLocationsTemplate = () => `${API_URL}/api/templates/locations`;
export const downloadOpeningBalancesTemplate = () => `${API_URL}/api/templates/opening-balances`;

export const importLocations = (file) => {
  const formData = new FormData();
  formData.append('file', file);
  return api.post('/import/locations', formData, {
    headers: { 'Content-Type': 'multipart/form-data' }
  });
};

export const importOpeningBalances = (file) => {
  const formData = new FormData();
  formData.append('file', file);
  return api.post('/import/opening-balances', formData, {
    headers: { 'Content-Type': 'multipart/form-data' }
  });
};

// Categories
export const getCategories = (species) => api.get('/categories', { params: { species } });

// Diseases
export const getDiseases = (species) => api.get('/diseases', { params: species ? { species } : {} });
export const createDisease = (data) => api.post('/diseases', data);
export const updateDisease = (id, data) => api.put(`/diseases/${id}`, data);
export const deleteDisease = (id) => api.delete(`/diseases/${id}`);

// Opening Balances
export const getOpeningBalances = (params) => api.get('/opening-balances', { params });
export const createOpeningBalance = (data) => api.post('/opening-balances', data);
export const updateOpeningBalance = (id, data) => api.put(`/opening-balances/${id}`, data);

// Daily Logs
export const getDailyLogs = (params) => api.get('/daily-logs', { params });
export const getDailyLog = (id) => api.get(`/daily-logs/${id}`);
export const createDailyLog = (data) => api.post('/daily-logs', data);
export const updateDailyLog = (id, data) => api.put(`/daily-logs/${id}`, data);
export const lockDailyLog = (id) => api.post(`/daily-logs/${id}/lock`);

// Events (Admin only)
export const createEvent = (logId, data) => api.post(`/daily-logs/${logId}/events`, data);
export const updateEvent = (id, data) => api.put(`/events/${id}`, data);
export const deleteEvent = (id) => api.delete(`/events/${id}`);

// Stock Levels
export const getStockLevels = (params) => api.get('/stock-levels', { params });

// Dashboard
export const getDashboard = (params) => api.get('/dashboard', { params });

// Reports
export const getDailyReport = (date) => api.get('/reports/daily', { params: { report_date: date } });
export const getRangeReport = (params) => api.get('/reports/range', { params });
export const getAnalyticsReport = (params) => api.get('/reports/analytics', { params });
export const getDetailedReport = (params) => api.get('/reports/detailed', { params });

// Animals
export const getAnimals = (params) => api.get('/animals', { params });
export const getAnimal = (id) => api.get(`/animals/${id}`);
export const createAnimal = (data) => api.post('/animals', data);
export const updateAnimal = (id, data) => api.put(`/animals/${id}`, data);
export const transferAnimal = (id, data) => api.post(`/animals/${id}/transfer`, data);
export const bulkImportAnimals = (file) => {
  const formData = new FormData();
  formData.append('file', file);
  return api.post('/animals/bulk-import', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
};
export const downloadAnimalsTemplate = () => `${API_URL}/api/templates/animals`;

// Health Intervals
export const getHealthIntervals = (params) => api.get('/health-intervals', { params });
export const createHealthInterval = (data) => api.post('/health-intervals', data);
export const updateHealthInterval = (id, data) => api.put(`/health-intervals/${id}`, data);
export const deleteHealthInterval = (id) => api.delete(`/health-intervals/${id}`);

// Farm Health Events
export const getFarmHealthEvents = (params) => api.get('/farm-health', { params });
export const getFarmHealthEventById = (id) => api.get(`/farm-health/${id}`);
export const createFarmHealthEvent = (data) => api.post('/farm-health', data);
export const updateFarmHealthEvent = (id, data) => api.put(`/farm-health/${id}`, data);
export const deleteFarmHealthEvent = (id) => api.delete(`/farm-health/${id}`);
export const getLastEvents = (params) => api.get('/farm-health/last-events', { params });
export const getUpcomingHealthEvents = (params) => api.get('/farm-health/upcoming', { params });
export const getProductSuggestions = (params) => api.get('/farm-health/product-suggestions', { params });

// Vaccine Types
export const getVaccineTypes = (species) => api.get('/vaccine-types', { params: species ? { species } : {} });
export const createVaccineType = (data) => api.post('/vaccine-types', data);
export const updateVaccineType = (id, data) => api.put(`/vaccine-types/${id}`, data);
export const deleteVaccineType = (id) => api.delete(`/vaccine-types/${id}`);
export const getLastVaccinations = () => api.get('/farm-health-events/last-vaccinations');

// Reproduction (backend: docs/decisions/0008)
// `period` is a year number, or { date_from, date_to } (YYYY-MM-DD) for a custom range.
export const getReproductionAnalytics = (locationId, period) =>
  api.get('/analytics/reproduction', {
    params: typeof period === 'object' && period !== null
      ? { location_id: locationId, date_from: period.date_from, date_to: period.date_to }
      : { location_id: locationId, year: period },
  });
export const getReproductiveCycles = (params) => api.get('/reproductive-cycles', { params });
export const getReproductiveCycle = (id) => api.get(`/reproductive-cycles/${id}`);
export const createReproductiveCycle = (data) => api.post('/reproductive-cycles', data);
export const updateReproductiveCycle = (id, data) => api.put(`/reproductive-cycles/${id}`, data);
// Cycle results: close old cycles (admin) and change history
export const getCycleCloseCandidates = (params) => api.get('/cycle-outcomes/candidates', { params });
export const applyCycleOutcomes = (data) => api.post('/cycle-outcomes/apply', data);
export const previewCycleOutcomesCsv = (formData, params) =>
  api.post('/cycle-outcomes/csv-preview', formData, { params, headers: { 'Content-Type': 'multipart/form-data' } });
export const getCycleChanges = (id) => api.get(`/reproductive-cycles/${id}/changes`);
export const getBullAssignments = (params) => api.get('/bull-assignments', { params });
export const createBullAssignment = (data) => api.post('/bull-assignments', data);
export const updateBullAssignment = (id, data) => api.put(`/bull-assignments/${id}`, data);
export const getBCSRecords = (params) => api.get('/bcs-records', { params });
export const createBCSRecord = (data) => api.post('/bcs-records', data);
export const searchAnimals = (params) => api.get('/animals', { params });

// Animal profile (backend: docs/decisions/0008)
export const getAnimalDetail = (id) => api.get(`/animals/${id}`);
export const getAnimalTimeline = (id) => api.get(`/animals/${id}/timeline`);
export const getAnimalReproductiveHistory = (id) => api.get(`/animals/${id}/reproductive-history`);
// Family tab (decision 0015); setAnimalDam is admin-only on the backend.
export const getAnimalFamily = (id) => api.get(`/animals/${id}/family`);
export const setAnimalDam = (id, data) => api.post(`/animals/${id}/dam`, data);
export const getAnimalPhotos = (id) => api.get(`/animals/${id}/photos`);
export const uploadAnimalPhoto = (id, formData) =>
  api.post(`/animals/${id}/photos`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
export const updateAnimalPhoto = (id, photoId, data) => api.put(`/animals/${id}/photos/${photoId}`, data);
export const deleteAnimalPhoto = (id, photoId) => api.delete(`/animals/${id}/photos/${photoId}`);
export const getAnimalNotes = (id) => api.get(`/animals/${id}/notes`);
export const createAnimalNote = (id, data) => api.post(`/animals/${id}/notes`, data);
export const updateAnimalNote = (id, noteId, data) => api.put(`/animals/${id}/notes/${noteId}`, data);
export const deleteAnimalNote = (id, noteId) => api.delete(`/animals/${id}/notes/${noteId}`);
export const getAnimalBCSHistory = (id) => api.get('/bcs-records', { params: { animal_id: id } });

// Animal register: movement history + reconciliation (backend: docs/decisions/0009)
export const getAnimalLocationHistory = (id) =>
  api.get(`/animals/${id}/location-history`);

export const getRegisterReconciliation = () =>
  api.get('/animals/register-reconciliation');

// Temp tags (backend: docs/decisions/0009 follow-up)
export const replaceAnimalTag = (id, newTagNumber) =>
  api.post(`/animals/${id}/replace-tag`, { new_tag_number: newTagNumber });

export default api;

// Additional animal identifiers and baseline import
export const getAnimalIdentifiers = (animalId) => api.get(`/animals/${animalId}/identifiers`);
export const createAnimalIdentifier = (animalId, data) => api.post(`/animals/${animalId}/identifiers`, data);
export const updateAnimalIdentifier = (animalId, identifierId, data) =>
  api.put(`/animals/${animalId}/identifiers/${identifierId}`, data);
export const deleteAnimalIdentifier = (animalId, identifierId) =>
  api.delete(`/animals/${animalId}/identifiers/${identifierId}`);
export const lookupAnimalByIdentifier = (idType, idValue) =>
  api.get('/animals/lookup-by-id', { params: { id_type: idType, id_value: idValue } });
export const importAnimalIdentifiers = (file) => {
  const formData = new FormData();
  formData.append('file', file);
  return api.post('/admin/import/animal-identifiers', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
};

// Standalone reproductive events
export const getReproductiveSummary = (animalId) => api.get(`/animals/${animalId}/reproductive-summary`);
export const listReproductiveEvents = (animalId) => api.get(`/animals/${animalId}/reproductive-events`);
export const createReproductiveEvent = (animalId, data) => api.post(`/animals/${animalId}/reproductive-events`, data);
export const listRepeatBreeders = (params) => api.get('/animals/repeat-breeders', { params });
export const syncReproductiveStatus = () => api.post('/admin/tasks/sync-reproductive-status');

// Physical tag reconciliation sessions
export const createReconciliationSession = (data) => api.post("/reconciliation/sessions", data);
export const listReconciliationSessions = (params) => api.get("/reconciliation/sessions", { params });
export const getReconciliationSession = (id) => api.get(`/reconciliation/sessions/${id}`);
export const reprocessReconciliationSession = (id) => api.post(`/reconciliation/sessions/${id}/reprocess`);

// Bulk pregnancy diagnosis results
export const importPDTests = (file) => {
  const formData = new FormData();
  formData.append('file', file);
  return api.post('/admin/import/pd-tests', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
};

// Structured mortality reporting and settings
export const listDeathCauses = (params) => api.get('/death-causes', { params });
export const createDeathCause = (data) => api.post('/death-causes', data);
export const updateDeathCause = (id, data) => api.put(`/death-causes/${id}`, data);
export const deleteDeathCause = (id) => api.delete(`/death-causes/${id}`);
export const getMortalityThresholds = () => api.get('/settings/mortality-thresholds');
export const updateMortalityThresholds = (data) => api.put('/settings/mortality-thresholds', data);
export const getMortalityReport = (params) => api.get('/reports/mortality', { params });

// Current herd reproductive status board
export const getReproductiveStatusBoard = (params) => api.get('/reproduction/status-board', { params });

// Category transitions (rules, queue, confirmation, history)
export const getTransitionRules = () => api.get('/admin/transition-rules');
export const updateTransitionRule = (id, data) => api.put(`/admin/transition-rules/${id}`, data);
export const getTransitionQueue = (params) => api.get('/animals/transition-queue', { params });
export const confirmTransition = (animalId, data) => api.post(`/animals/${animalId}/confirm-transition`, data);
export const bulkConfirmTransitions = (data) => api.post('/animals/bulk-confirm-transitions', data);
export const getAnimalTransitionHistory = (animalId) => api.get(`/animals/${animalId}/transition-history`);

// Paginated daily-log timeline; the original activity timeline helper is unchanged.
export const getAnimalDailyLogTimeline = (animalId, params) => api.get(`/animals/${animalId}/daily-log-timeline`, { params });

// Report tabs: ledger sales (existing endpoint) and reproduction reports.
export const getSalesReport = (params) => api.get('/reports/sales', { params });
export const getCalvingReport = (params) => api.get('/reports/calving', { params });
export const getReproductiveStatusReport = (params) => api.get('/reports/reproductive-status', { params });
export const getAbortionsReport = (params) => api.get('/reports/abortions', { params });

// Reproduction KPIs for one species (omit species for all). `period` as in getReproductionAnalytics.
export const getReproductionAnalyticsForSpecies = (locationId, period, species) =>
  api.get('/analytics/reproduction', {
    params: { location_id: locationId, species, date_from: period.date_from, date_to: period.date_to },
  });

export const createBirth = (data) => api.post('/births', data);
export const getToTag = () => api.get('/animals/to-tag');

// Structured death logging from the animal register.
export const recordAnimalDeath = (id, data) => api.post(`/animals/${id}/death`, data);

// Death list / record / export. `search` is a query string built by lib/deathLinks.js
// (repeated keys such as farm=1&farm=2, which FastAPI reads as lists).
export const getDeaths = (search) => api.get(`/deaths?${search}`);
export const getDeath = (id, animalId) => api.get(`/deaths/${id}`, { params: animalId ? { animal_id: animalId } : {} });
export const exportDeaths = (search, format) => api.get(`/deaths/export?${search}${search ? '&' : ''}format=${format}`, { responseType: 'blob' });

// People (Settings → People) and death reviews (decision 0020). Reads: any role; writes: admin.
export const getPeople = (params) => api.get('/people', { params });
export const createPerson = (data) => api.post('/people', data);
export const updatePerson = (id, data) => api.put(`/people/${id}`, data);
export const getDeathReviewSummary = () => api.get('/death-reviews/summary');
export const getDeathReviews = (params) => api.get('/death-reviews', { params });
export const getDeathReview = (id) => api.get(`/death-reviews/${id}`);
export const createDeathReview = (data) => api.post('/death-reviews', data);
export const saveDeathReview = (id, data) => api.put(`/death-reviews/${id}`, data);
export const submitDeathReview = (id) => api.post(`/death-reviews/${id}/submit`);
export const deleteDeathReview = (id, reason) => api.delete(`/death-reviews/${id}`, { params: reason ? { reason } : {} });
export const getTreatmentPrefill = (id) => api.get(`/death-reviews/${id}/treatment-prefill`);
export const addReviewAction = (id, data) => api.post(`/death-reviews/${id}/actions`, data);
export const updateReviewAction = (id, actionId, data) => api.put(`/death-reviews/${id}/actions/${actionId}`, data);
export const uploadReviewFile = (id, formData) => api.post(`/death-reviews/${id}/files`, formData, {
  headers: { 'Content-Type': 'multipart/form-data' },
});
export const deleteReviewFile = (id, fileId) => api.delete(`/death-reviews/${id}/files/${fileId}`);

// Mortality analytics and sudden-death alerts (decision 0021). `search` is built by lib/deathLinks.js
// deathsSearch, so list params repeat (farm=1&farm=2) as the backend expects.
export const getMortalityAnalytics = (search) => api.get(`/reports/mortality/analytics?${search}`);
export const getMortalityAlerts = (params) => api.get('/mortality-alerts', { params });
export const acknowledgeMortalityAlert = (id, note) => api.post(`/mortality-alerts/${id}/acknowledge`, { note });

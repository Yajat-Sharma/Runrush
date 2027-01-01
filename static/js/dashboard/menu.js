// Side menu and popup actions

// Register actions with the central CSP actions dispatcher
window.RR_ACTIONS = window.RR_ACTIONS || {};
window.RR_ACTIONS.dismissFlash = function() {
  var el = this.parentElement || this.closest('.flash-banner') || this.closest('.alert');
  if (el) el.remove();
};
window.RR_ACTIONS.switchTab = function(tab) {
  if (typeof switchTab === 'function') return switchTab(tab, this);
};
window.RR_ACTIONS.markAllAsRead = function(e) {
  if (typeof markAllAsRead === 'function') return markAllAsRead(e);
};
window.RR_ACTIONS.closeNotifications = function(e) {
  if (e && e.preventDefault) e.preventDefault();
  if (e && e.stopPropagation) e.stopPropagation();
  var bellBtn = document.getElementById('notificationDropdown');
  if (bellBtn && window.bootstrap) {
    bootstrap.Dropdown.getOrCreateInstance(bellBtn).hide();
  }
};
window.RR_ACTIONS.syncNow = function() {
  if (typeof syncNow === 'function') return syncNow();
};
window.RR_ACTIONS.drawerGo = function(dest, e) {
  if (e && e.preventDefault) e.preventDefault();
  if (typeof drawerGo === 'function') return drawerGo(dest);
};
window.RR_ACTIONS.drawerGoProfile = function(e) {
  if (e && e.preventDefault) e.preventDefault();
  if (typeof drawerGo === 'function') return drawerGo('profile');
};
window.RR_ACTIONS.goToLeaderboard = function(e) {
  if (e && e.stopPropagation) e.stopPropagation();
  var nav = document.querySelector('.tab-nav-item[data-tab="leaderboard"]');
  if (typeof switchTab === 'function') switchTab('leaderboard', nav);
};
window.RR_ACTIONS.triggerInstallPrompt = function() {
  if (window.triggerInstallPrompt) window.triggerInstallPrompt();
};
window.RR_ACTIONS.stopPropagation = function(e) {
  if (e && e.stopPropagation) e.stopPropagation();
};
window.RR_ACTIONS.toggleGoalEdit = function(e) {
  if (typeof toggleGoalEdit === 'function') return toggleGoalEdit(e);
};
window.RR_ACTIONS.saveWeeklyGoal = function() {
  if (typeof saveWeeklyGoal === 'function') return saveWeeklyGoal();
};
window.RR_ACTIONS.saveMonthlyGoal = function() {
  if (typeof saveMonthlyGoal === 'function') return saveMonthlyGoal();
};
window.RR_ACTIONS.dismissLogRunIntro = function() {
  if (typeof dismissLogRunIntro === 'function') return dismissLogRunIntro();
};
window.RR_ACTIONS.openGoalModal = function() {
  if (typeof openGoalModal === 'function') return openGoalModal();
};
window.RR_ACTIONS.openGoalModalStop = function(e) {
  if (e && e.stopPropagation) e.stopPropagation();
  if (typeof openGoalModal === 'function') return openGoalModal();
};
window.RR_ACTIONS.showGoalBuilder = function() {
  if (typeof showGoalBuilder === 'function') return showGoalBuilder();
};
window.RR_ACTIONS.openImportTab = function(tab) {
  if (typeof openImportTab === 'function') return openImportTab(tab);
};
window.RR_ACTIONS.openLiveRunTracker = function() {
  if (typeof openLiveRunTracker === 'function') return openLiveRunTracker();
};
window.RR_ACTIONS.triggerWpTake = function() {
  var el = document.getElementById('wpTakeInput');
  if (el) el.click();
};
window.RR_ACTIONS.triggerWpUpload = function() {
  var el = document.getElementById('wpUploadInput');
  if (el) el.click();
};
window.RR_ACTIONS.triggerStravaCsv = function(e) {
  if (e && e.target && e.target.id === 'stravaCsvInput') return;
  var el = document.getElementById('stravaCsvInput');
  if (el) el.click();
};
window.RR_ACTIONS.triggerScreenshotInput = function(e) {
  if (e && e.target && e.target.id === 'screenshotInput') return;
  var el = document.getElementById('screenshotInput');
  if (el) el.click();
};
window.RR_ACTIONS.handleWatchPhotoSelected = function(e) {
  if (typeof handleWatchPhotoSelected === 'function') return handleWatchPhotoSelected(this);
};
window.RR_ACTIONS.handleCsvFileSelected = function(e) {
  if (typeof handleCsvFileSelected === 'function') return handleCsvFileSelected(this);
};
window.RR_ACTIONS.handleScreenshotSelected = function(e) {
  if (typeof handleScreenshotSelected === 'function') return handleScreenshotSelected(this);
};
window.RR_ACTIONS.resetWatchPhotoModal = function() {
  if (typeof resetWatchPhotoModal === 'function') return resetWatchPhotoModal();
};
window.RR_ACTIONS.uploadAndParseWatchPhoto = function() {
  if (typeof uploadAndParseWatchPhoto === 'function') return uploadAndParseWatchPhoto();
};
window.RR_ACTIONS.confirmWatchPhotoImport = function() {
  if (typeof confirmWatchPhotoImport === 'function') return confirmWatchPhotoImport();
};
window.RR_ACTIONS.resetImportModal = function() {
  if (typeof resetImportModal === 'function') return resetImportModal();
};
window.RR_ACTIONS.uploadAndParseCsv = function() {
  if (typeof uploadAndParseCsv === 'function') return uploadAndParseCsv();
};
window.RR_ACTIONS.confirmBatchImport = function() {
  if (typeof confirmBatchImport === 'function') return confirmBatchImport();
};
window.RR_ACTIONS.resetScreenshotModal = function() {
  if (typeof resetScreenshotModal === 'function') return resetScreenshotModal();
};
window.RR_ACTIONS.uploadAndParseScreenshot = function() {
  if (typeof uploadAndParseScreenshot === 'function') return uploadAndParseScreenshot();
};
window.RR_ACTIONS.confirmScreenshotImport = function() {
  if (typeof confirmScreenshotImport === 'function') return confirmScreenshotImport();
};
window.RR_ACTIONS.shiftMonth = function(delta) {
  if (typeof shiftMonth === 'function') return shiftMonth(delta);
};
window.RR_ACTIONS.toggleRunCard = function(id) {
  if (typeof toggleRunCard === 'function') return toggleRunCard(id);
};
window.RR_ACTIONS.openRunTrailStory = function(id) {
  if (typeof openRunTrailStory === 'function') return openRunTrailStory(id);
  if (window.openRunTrailStory) return window.openRunTrailStory(id);
};
// Public/Private run switch: keep its words and icon in step with the box
function syncRunPrivacyLabel(box) {
  var row = box && box.closest('.rr-run-privacy');
  if (!row) return;
  var priv = box.checked;
  row.querySelector('[data-privacy-label]').textContent = priv ? 'Private run' : 'Public run';
  row.querySelector('[data-privacy-hint]').textContent = priv ? 'Only you can see it' : 'Friends can see and cheer it';
  row.querySelector('[data-privacy-icon]').className = 'fas ' + (priv ? 'fa-lock' : 'fa-lock-open');
}
window.syncRunPrivacyLabel = syncRunPrivacyLabel;
window.RR_ACTIONS.syncRunPrivacy = function(e) { syncRunPrivacyLabel(e && e.target ? e.target : this); };
document.addEventListener('DOMContentLoaded', function () {
  document.querySelectorAll('.rr-run-privacy input[type="checkbox"]').forEach(syncRunPrivacyLabel);
  var addModal = document.getElementById('addRunModal');
  if (addModal) addModal.addEventListener('show.bs.modal', function () {
    var box = document.getElementById('runPrivacyToggle');
    if (box) syncRunPrivacyLabel(box);
  });
});

window.RR_ACTIONS.handleDeleteClick = function() {
  if (typeof handleDeleteClick === 'function') return handleDeleteClick(this);
};
window.RR_ACTIONS.loadMoreRuns = function() {
  if (typeof loadMoreRuns === 'function') return loadMoreRuns();
};
window.RR_ACTIONS.goToLogRun = function() {
  if (typeof goToLogRun === 'function') return goToLogRun();
};
window.RR_ACTIONS.toggleHeatmapInfo = function(e) {
  if (typeof toggleHeatmapInfo === 'function') return toggleHeatmapInfo(e);
};
window.RR_ACTIONS.toggleAcwrInfo = function(e) {
  if (typeof toggleAcwrInfo === 'function') return toggleAcwrInfo(e);
};
window.RR_ACTIONS.loadProgressData = function(period) {
  if (typeof loadProgressData === 'function') return loadProgressData(period, this);
};
window.RR_ACTIONS.switchAchievementTab = function(tab) {
  if (typeof switchAchievementTab === 'function') return switchAchievementTab(tab);
};
window.RR_ACTIONS.closeShareCardBackdrop = function(e) {
  if (e && e.target === this && typeof closeShareCard === 'function') closeShareCard();
};
window.RR_ACTIONS.closeShareCard = function() {
  if (typeof closeShareCard === 'function') return closeShareCard();
};
window.RR_ACTIONS.downloadShareCard = function() {
  if (typeof downloadShareCard === 'function') return downloadShareCard();
};
window.RR_ACTIONS.shareShareCard = function() {
  if (typeof shareShareCard === 'function') return shareShareCard();
};
window.RR_ACTIONS.pickShareStyle = function(index) {
  if (typeof pickShareStyle === 'function') return pickShareStyle(index);
};
window.RR_ACTIONS.openShareCard = function(data) {
  // The dispatcher passes the click Event first when a button has no data-args,
  // so the run data has to come from the button's data-share attribute.
  var payload = null;
  if (this && this.dataset && this.dataset.share) {
    try { payload = JSON.parse(this.dataset.share); } catch (e) {}
  }
  if (!payload && data && data.distance_km !== undefined) payload = data;
  if (payload && typeof openShareCard === 'function') return openShareCard(payload);
};

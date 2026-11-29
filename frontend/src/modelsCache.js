// Lightweight localStorage persistence for fetched AI models, active model choice,
// and thinking level ('lite' | 'medium' | 'high').

const MODELS_KEY = 'hunar_available_models_v1';
const SELECTED_MODEL_KEY = 'hunar_selected_model_v1';
const THINKING_LEVEL_KEY = 'hunar_thinking_level_v1';

export function loadCachedModels() {
  try {
    const raw = localStorage.getItem(MODELS_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export function saveCachedModels(models) {
  try {
    const list = Array.isArray(models) ? models : [];
    localStorage.setItem(MODELS_KEY, JSON.stringify(list));
  } catch {
    // ignore quota / storage errors
  }
}

export function loadSelectedModel() {
  try {
    return localStorage.getItem(SELECTED_MODEL_KEY) || 'auto';
  } catch {
    return 'auto';
  }
}

export function saveSelectedModel(modelId) {
  try {
    localStorage.setItem(SELECTED_MODEL_KEY, modelId || 'auto');
  } catch {
    // ignore storage errors
  }
}

export function loadThinkingLevel() {
  try {
    const val = localStorage.getItem(THINKING_LEVEL_KEY);
    return val === 'lite' || val === 'high' ? val : 'medium';
  } catch {
    return 'medium';
  }
}

export function saveThinkingLevel(level) {
  try {
    const clean = level === 'lite' || level === 'high' ? level : 'medium';
    localStorage.setItem(THINKING_LEVEL_KEY, clean);
  } catch {
    // ignore storage errors
  }
}

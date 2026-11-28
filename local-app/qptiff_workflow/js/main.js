import { globalState } from './config.js';
import { apiFetch } from './api.js';
import { 
    renderLogin, 
    renderRegister, 
    renderSubmitter, 
    renderDoctor, 
    renderReviewer, 
    renderReviewerCase, 
    renderAdmin, 
    renderAuditLogPage, 
    renderStatisticsPage, 
    renderProbePage 
} from './views.js';
import { roles, CONFIG } from './config.js';

const view = document.getElementById('view');

export function setRoute(route) {
    window.location.hash = route;
}

export function getRoute() {
    return window.location.hash.replace(/^#\/?/, '') || 'login';
}

export function parseRoute(route = getRoute()) {
    if (route.startsWith('review/')) {
        return {
            name: 'review',
            caseId: route.slice('review/'.length),
        };
    }
    return { name: route };
}

async function loadCurrentUser() {
    try {
        globalState.currentUser = await apiFetch(`${CONFIG.API_BASE}/me`);
    } catch (error) {
        globalState.currentUser = null;
    }
}

export async function render() {
    await loadCurrentUser();
    const route = getRoute();
    const routeInfo = parseRoute(route);
    if (!globalState.currentUser && route !== 'register') {
        renderLogin();
        return;
    }
    if (route === 'register') {
        renderRegister();
        return;
    }
    const userRoute = globalState.currentUser?.role || 'login';
    const isAdminPage = ['audit', 'statistics', 'probes'].includes(routeInfo.name) && globalState.currentUser?.role === 'admin';
    
    if (route !== userRoute && route !== 'login' && !isAdminPage) {
        if (routeInfo.name === 'review' && globalState.currentUser?.role === 'reviewer') {
            await renderReviewerCase(routeInfo.caseId);
            return;
        }
        setRoute(userRoute);
        return;
    }
    
    if (userRoute === 'submitter') renderSubmitter(roles.submitter);
    else if (userRoute === 'doctor') renderDoctor(roles.doctor);
    else if (routeInfo.name === 'review' && globalState.currentUser?.role === 'reviewer') {
        await renderReviewerCase(routeInfo.caseId);
    } else if (userRoute === 'reviewer') renderReviewer(roles.reviewer);
    else if (userRoute === 'admin') {
        if (routeInfo.name === 'audit') await renderAuditLogPage();
        else if (routeInfo.name === 'statistics') await renderStatisticsPage();
        else if (routeInfo.name === 'probes') await renderProbePage();
        else await renderAdmin(roles.admin);
    }
    else renderLogin();
}

window.addEventListener('hashchange', render);
render();

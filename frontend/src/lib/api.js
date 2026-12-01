import axios from 'axios';
const api=axios.create({baseURL:import.meta.env.VITE_API_BASE_URL||'http://127.0.0.1:8000/api'});
export function setAuthToken(token){if(token)api.defaults.headers.common.Authorization=`Bearer ${token}`;else delete api.defaults.headers.common.Authorization;}
api.interceptors.response.use(response=>response,error=>{if(error.response?.status===401&&api.defaults.headers.common.Authorization){setAuthToken(null);window.dispatchEvent(new Event('claimguard:auth-expired'));}return Promise.reject(error);});
export default api;

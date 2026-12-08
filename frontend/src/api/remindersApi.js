

import { http } from "./http";

const BASE = "/api/v1/notifications";

export const remindersApi = {
  list: ({
    patientId,
    limit = 20,
    offset = 0,
    unreadOnly = false,
  } = {}) => {
    const params = {
      limit,
      offset,
      unread_only: unreadOnly,
    };

    // Le patient connecté n'a pas besoin d'envoyer son patient_id.
    // Pour un médecin (ADMIN), le patient_id est obligatoire.
    if (patientId) {
      params.patient_id = patientId;
    }

    return http.get(BASE, { params }).then((response) => response.data);
  },

  markAsRead: (notificationId) =>
    http
      .patch(`${BASE}/${notificationId}/read`)
      .then((response) => response.data),

  markAllAsRead: (patientId) =>
    http
      .patch(`${BASE}/read-all`, null, {
        params: patientId ? { patient_id: patientId } : undefined,
      })
      .then((response) => response.data),

  unreadCount: (patientId) =>
    http
      .get(`${BASE}/unread-count`, {
        params: patientId ? { patient_id: patientId } : undefined,
      })
      .then((response) => response.data),

  create: (payload) =>
    http.post(BASE, payload).then((response) => response.data),

  remove: (notificationId) => http.delete(`${BASE}/${notificationId}`),

  get: (notificationId) =>
    http
      .get(`${BASE}/${notificationId}`)
      .then((response) => response.data),
};

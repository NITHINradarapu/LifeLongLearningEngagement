import React from 'react';
import { createRoot } from 'react-dom/client';
import { readPayload } from './utils/api';
import LearnRoom from './islands/LearnRoom';
import TakeAssessment from './islands/TakeAssessment';
import StudentAssessments from './islands/StudentAssessments';
import StudentAnalytics from './islands/StudentAnalytics';
import AdminAtRisk from './islands/AdminAtRisk';
import AdminStudentDetail from './islands/AdminStudentDetail';
import ReviewSession from './islands/ReviewSession';

const ISLANDS = {
  'react-learn-root': { Component: LearnRoom, payloadId: 'learn-payload' },
  'react-take-assessment-root': { Component: TakeAssessment, payloadId: 'take-assessment-payload' },
  'react-student-assessments-root': { Component: StudentAssessments, payloadId: 'student-assessments-payload' },
  'react-analytics-root': { Component: StudentAnalytics, payloadId: 'analytics-payload' },
  'react-admin-at-risk-root': { Component: AdminAtRisk, payloadId: 'admin-at-risk-payload' },
  'react-admin-student-detail-root': { Component: AdminStudentDetail, payloadId: 'admin-student-detail-payload' },
  'react-reviews-root': { Component: ReviewSession, payloadId: 'reviews-payload' },
};

function mountIslands() {
  Object.entries(ISLANDS).forEach(([rootId, { Component, payloadId }]) => {
    const container = document.getElementById(rootId);
    if (!container) return;
    const payload = readPayload(payloadId);
    if (!payload) return;
    createRoot(container).render(
      <React.StrictMode>
        <Component payload={payload} />
      </React.StrictMode>
    );
  });
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', mountIslands);
} else {
  mountIslands();
}

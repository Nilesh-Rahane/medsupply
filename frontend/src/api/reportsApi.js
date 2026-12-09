import { analyticsApi } from './analyticsApi'
import { expiryApi } from './expiryApi'
import { facilitiesApi } from './facilitiesApi'
import { inventoryApi } from './inventoryApi'
import { predictionsApi } from './predictionsApi'
import { procurementApi } from './procurementApi'
import { redistributionApi } from './redistributionApi'
import { surplusApi } from './surplusApi'

export const reportsApi = {
  async loadAll({ horizonDays = 14, facilityId = '' } = {}) {
    const [
      analyticsOverview,
      facilityAnalytics,
      predictionsOverview,
      modelPerformance,
      expiryOverview,
      surplusOverview,
      redistributionSummary,
      redistributionList,
      procurementSummary,
      procurementList,
      facilitiesRes,
      medicinesRes,
    ] = await Promise.all([
      analyticsApi.getOverview(),
      facilityId ? analyticsApi.getFacilityInventory(facilityId).catch(() => null) : Promise.resolve(null),
      predictionsApi.getOverview({ horizon_days: horizonDays }),
      predictionsApi.getModelPerformance().catch(() => null),
      expiryApi.getOverview(facilityId ? { facility_id: facilityId } : undefined),
      surplusApi.getOverview(),
      redistributionApi.getSummary(),
      redistributionApi.listRecommendations({ page: 1, page_size: 200 }),
      procurementApi.getSummary(),
      procurementApi.listRecommendations({ page: 1, page_size: 200 }),
      facilitiesApi.list({ page: 1, page_size: 100 }),
      inventoryApi.listMedicines({ page: 1, page_size: 100 }),
    ])

    return {
      analyticsOverview,
      facilityAnalytics,
      predictionsOverview,
      modelPerformance,
      expiryOverview,
      surplusOverview,
      redistributionSummary,
      redistributionProposals: redistributionList?.items || [],
      procurementRecords: procurementList?.items || [],
      procurementSummary,
      facilities: facilitiesRes?.items || [],
      medicines: medicinesRes?.items || [],
    }
  },
  getFacilityDetail: (facilityId) => analyticsApi.getFacilityInventory(facilityId),
  getTransferAuditTrail: (transferId) =>
    redistributionApi.getAuditTrail(transferId, { page: 1, page_size: 50 }),
}

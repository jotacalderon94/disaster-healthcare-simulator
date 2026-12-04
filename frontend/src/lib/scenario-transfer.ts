export type DemandScenarioTransfer = {
  label: string;
  supported: boolean;
  unsupportedReason?: string;
  request: Record<string, unknown>;
};

export type CapacityScenarioTransfer = {
  label: string;
  request: {
    time_horizon_hours: number;
    arrival_distribution?: Array<{ bucket_id: string; start_hour: number; end_hour: number; proportion: number }>;
    ed_treatment_duration_hours: number;
    acute_inpatient_los_hours: number;
    critical_inpatient_los_hours: number;
    ed_available_hours_per_day?: number;
    network_intervention: Record<string, number | boolean>;
    hospital_interventions: Record<string, Record<string, number | boolean>>;
  };
};

export type ScenarioTransferAction<T> = { token: number; scenario: T };

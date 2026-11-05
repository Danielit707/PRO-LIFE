import React, { useState } from 'react';
import { AlertCircle, BrainCircuit, Play, RefreshCw } from 'lucide-react';

interface RegressionMetrics {
  mae: number;
  rmse: number;
}

interface PerMarkerMetrics {
  measurement_count: number;
  baseline: RegressionMetrics;
  neo4j_graph_neighbors: RegressionMetrics;
  knowledge_graph_gnn: RegressionMetrics;
  mae_improvement_vs_baseline_percent: number | null;
  rmse_improvement_vs_baseline_percent: number | null;
}

interface KgGnnReport {
  study_accession: string;
  sample_count: number;
  measurement_count: number;
  intervention_mode_counts: Record<string, number>;
  baseline: RegressionMetrics & { method: string };
  neo4j_graph_neighbors: RegressionMetrics & { method: string };
  knowledge_graph_gnn: RegressionMetrics & {
    method: string;
    improvement_vs_baseline_mae_percent: number | null;
    improvement_vs_baseline_rmse_percent: number | null;
    improvement_vs_neighbor_mae_percent: number | null;
    improvement_vs_neighbor_rmse_percent: number | null;
    epochs_per_fold: number;
    saved_model_artifact: boolean;
  };
  per_marker: Record<string, PerMarkerMetrics>;
  macro_average_marker_improvement_percent: {
    mae: number;
    rmse: number;
  };
  graph_database: {
    engine: string;
    graph_nodes: Record<string, number>;
  };
  scientific_scope: string;
  review_status: string;
}

async function readError(response: Response): Promise<string> {
  const body = await response.json().catch(() => null);
  if (typeof body?.detail === 'string') return body.detail;
  if (typeof body?.error === 'string') return body.error;
  return `Request failed with HTTP ${response.status}.`;
}

function formatMetric(value: number): string {
  return value.toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function formatImprovement(value: number | null): string {
  if (value === null) return 'n/a';
  return `${value > 0 ? '+' : ''}${value.toFixed(2)}%`;
}

function changeClass(value: number | null): string {
  if (value === null) return 'text-slate-400';
  return value > 0 ? 'text-emerald-300' : 'text-rose-300';
}

export const KnowledgeGraphGNNWorkbench: React.FC<{ trainingEnabled: boolean }> = ({
  trainingEnabled,
}) => {
  const [report, setReport] = useState<KgGnnReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isRunning, setIsRunning] = useState(false);

  const runBenchmark = async () => {
    setError(null);
    setIsRunning(true);
    try {
      const response = await fetch('/api/v1/research/gdf11/kg-gnn-benchmark', {
        method: 'POST',
      });
      if (!response.ok) throw new Error(await readError(response));
      setReport(await response.json());
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : 'Knowledge-graph GNN benchmark failed.'
      );
    } finally {
      setIsRunning(false);
    }
  };

  return (
    <section id="neo4j-kg-gnn" className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-purple-300">
            <BrainCircuit className="h-5 w-5" />
            <h2 className="text-xl font-bold text-slate-100">Neo4j knowledge-graph GNN</h2>
          </div>
          <p className="mt-1 text-sm text-slate-400">
            Train on the Neo4j evidence graph and compare leave-one-sample-out predictions.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void runBenchmark()}
          disabled={isRunning || !trainingEnabled}
          className="inline-flex items-center gap-2 rounded-lg bg-purple-600 px-4 py-2 text-sm font-semibold text-white hover:bg-purple-500 disabled:cursor-wait disabled:opacity-60"
        >
          {isRunning ? (
            <RefreshCw className="h-4 w-4 animate-spin" />
          ) : report ? (
            <RefreshCw className="h-4 w-4" />
          ) : (
            <Play className="h-4 w-4" />
          )}
          {isRunning
            ? 'Training folds…'
            : !trainingEnabled
              ? 'Research training disabled'
              : report
                ? 'Run benchmark again'
                : 'Train and benchmark KG-GNN'}
        </button>
      </div>

      {!trainingEnabled && (
        <div className="rounded-xl border border-slate-700 bg-slate-900/70 p-3 text-sm text-slate-300">
          KG-GNN training is disabled by default. In a trusted local research environment, set
          <code> ENABLE_RESEARCH_TRAINING=true</code> and restart the backend to run it. This flag
          is not authentication; do not enable research routes on a public deployment.
        </div>
      )}

      <div className="rounded-2xl border border-amber-500/30 bg-amber-950/20 p-4 text-sm text-amber-100">
        This is a true relation-aware GNN over Neo4j <code>Study</code>, <code>Sample</code>,
        <code> Condition</code>, <code>Measurement</code>, <code>Marker</code>, and
        <code> Protein</code> nodes. Intervention mode is an explicit node feature. The current
        dataset has only one administered protein and no genetic-perturbation examples, so this
        benchmark evaluates within-study transcript interpolation—not new-protein rejuvenation.
      </div>

      {error && (
        <div role="alert" className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-950/30 p-3 text-sm text-rose-200">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {!report && !error && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 text-sm text-slate-400">
          Each evaluation fold trains a fresh GNN on Neo4j graph labels from the other 15 samples,
          then predicts all five marker values for the held-out sample. The fold models are discarded
          after scoring; no production model artifact is created from this small study.
        </div>
      )}

      {report && (
        <div className="space-y-5">
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <MetricCard
              label="GNN pooled MAE"
              value={formatMetric(report.knowledge_graph_gnn.mae)}
              detail={`vs mean baseline: ${formatImprovement(report.knowledge_graph_gnn.improvement_vs_baseline_mae_percent)}`}
              valueClass={changeClass(report.knowledge_graph_gnn.improvement_vs_baseline_mae_percent)}
            />
            <MetricCard
              label="GNN pooled RMSE"
              value={formatMetric(report.knowledge_graph_gnn.rmse)}
              detail={`vs mean baseline: ${formatImprovement(report.knowledge_graph_gnn.improvement_vs_baseline_rmse_percent)}`}
              valueClass={changeClass(report.knowledge_graph_gnn.improvement_vs_baseline_rmse_percent)}
            />
            <MetricCard
              label="Compared with neighbor average"
              value={`MAE ${formatImprovement(report.knowledge_graph_gnn.improvement_vs_neighbor_mae_percent)}`}
              detail={`RMSE ${formatImprovement(report.knowledge_graph_gnn.improvement_vs_neighbor_rmse_percent)}`}
              valueClass={changeClass(report.knowledge_graph_gnn.improvement_vs_neighbor_mae_percent)}
            />
            <MetricCard
              label={`${report.study_accession} graph`}
              value={`${report.sample_count} samples`}
              detail={`${report.measurement_count} labels · ${report.graph_database.graph_nodes.conditions} conditions · ${report.knowledge_graph_gnn.epochs_per_fold} epochs/fold`}
              valueClass="text-slate-100"
            />
          </div>

          <div className="grid gap-5 xl:grid-cols-[1fr_1.2fr]">
            <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
              <h3 className="mb-4 font-semibold text-slate-100">Three-way comparison</h3>
              <div className="grid gap-3 sm:grid-cols-3">
                <MetricCard
                  label="Training mean"
                  value={`MAE ${formatMetric(report.baseline.mae)}`}
                  detail={`RMSE ${formatMetric(report.baseline.rmse)}`}
                  valueClass="text-slate-100"
                />
                <MetricCard
                  label="Neo4j neighbor mean"
                  value={`MAE ${formatMetric(report.neo4j_graph_neighbors.mae)}`}
                  detail={`RMSE ${formatMetric(report.neo4j_graph_neighbors.rmse)}`}
                  valueClass="text-cyan-200"
                />
                <MetricCard
                  label="Relational KG-GNN"
                  value={`MAE ${formatMetric(report.knowledge_graph_gnn.mae)}`}
                  detail={`RMSE ${formatMetric(report.knowledge_graph_gnn.rmse)}`}
                  valueClass="text-purple-200"
                />
              </div>
              <p className="mt-4 text-xs leading-relaxed text-slate-500">{report.scientific_scope}</p>
              <p className="mt-2 text-xs text-slate-500">
                Samples by intervention mode:{' '}
                {Object.entries(report.intervention_mode_counts)
                  .map(([mode, count]) => `${mode}: ${count}`)
                  .join(' · ')}
              </p>
            </div>

            <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
              <h3 className="mb-4 font-semibold text-slate-100">Per-marker GNN results</h3>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[620px] text-left text-xs">
                  <thead className="text-slate-400">
                    <tr>
                      <th className="pb-2 pr-3">Marker</th>
                      <th className="pb-2 pr-3">Baseline MAE</th>
                      <th className="pb-2 pr-3">Neighbor MAE</th>
                      <th className="pb-2 pr-3">GNN MAE</th>
                      <th className="pb-2">GNN vs baseline</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(report.per_marker).map(([marker, metrics]) => (
                      <tr key={marker} className="border-t border-slate-800 text-slate-200">
                        <td className="py-2 pr-3">{marker}</td>
                        <td className="py-2 pr-3 font-mono">{formatMetric(metrics.baseline.mae)}</td>
                        <td className="py-2 pr-3 font-mono">{formatMetric(metrics.neo4j_graph_neighbors.mae)}</td>
                        <td className="py-2 pr-3 font-mono">{formatMetric(metrics.knowledge_graph_gnn.mae)}</td>
                        <td className={`py-2 font-mono ${changeClass(metrics.mae_improvement_vs_baseline_percent)}`}>
                          {formatImprovement(metrics.mae_improvement_vs_baseline_percent)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="mt-3 text-xs text-slate-500">
                Positive improvement means lower prediction error. Values are median-ratio normalized
                RNA counts; source records remain {report.review_status}.
              </p>
            </div>
          </div>

          <p className="text-xs text-slate-500">
            Macro-average per-marker improvement: MAE{' '}
            {formatImprovement(report.macro_average_marker_improvement_percent.mae)}, RMSE{' '}
            {formatImprovement(report.macro_average_marker_improvement_percent.rmse)}. This
            transductive, one-study benchmark does not establish accuracy on unseen proteins,
            intervention modes, or studies. No trained model is saved.
          </p>
        </div>
      )}
    </section>
  );
};

const MetricCard: React.FC<{
  label: string;
  value: string;
  detail: string;
  valueClass: string;
}> = ({ label, value, detail, valueClass }) => (
  <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
    <p className="text-xs font-medium text-slate-400">{label}</p>
    <p className={`mt-2 text-lg font-bold ${valueClass}`}>{value}</p>
    <p className="mt-1 text-xs leading-relaxed text-slate-500">{detail}</p>
  </div>
);

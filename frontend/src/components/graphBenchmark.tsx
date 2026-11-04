import React, { useState } from 'react';
import { AlertCircle, Database, Network, Play, RefreshCw } from 'lucide-react';

const neo4jBrowserUrl =
  process.env.NEXT_PUBLIC_NEO4J_BROWSER_URL || 'http://localhost:7474';

interface RegressionMetrics {
  mae: number;
  rmse: number;
}

interface MarkerMetrics {
  measurement_count: number;
  baseline: RegressionMetrics;
  neo4j_graph: RegressionMetrics;
  mae_improvement_percent: number | null;
  rmse_improvement_percent: number | null;
}

interface BenchmarkReport {
  study_accession: string;
  sample_count: number;
  measurement_count: number;
  independent_studies: number;
  intervention_proteins: string[];
  baseline: RegressionMetrics & { method: string };
  neo4j_graph: RegressionMetrics & { method: string };
  mae_improvement_percent: number | null;
  rmse_improvement_percent: number | null;
  macro_average_marker_improvement_percent: {
    mae: number;
    rmse: number;
  };
  per_marker: Record<string, MarkerMetrics>;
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
  return `Benchmark request failed with HTTP ${response.status}.`;
}

function formatMetric(value: number): string {
  return value.toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function formatImprovement(value: number | null): string {
  if (value === null) return 'n/a';
  return `${value > 0 ? '+' : ''}${value.toFixed(2)}%`;
}

function improvementClass(value: number | null): string {
  if (value === null) return 'text-slate-400';
  return value > 0 ? 'text-emerald-300' : 'text-rose-300';
}

function formatNodeCounts(counts: Record<string, number>): string {
  const labels: Record<string, [string, string]> = {
    studies: ['study', 'studies'],
    samples: ['sample', 'samples'],
    conditions: ['condition', 'conditions'],
    markers: ['marker', 'markers'],
    measurements: ['measurement', 'measurements'],
  };
  return Object.entries(counts)
    .map(([type, count]) => {
      const [singular, plural] = labels[type] ?? [type, `${type}s`];
      return `${count} ${count === 1 ? singular : plural}`;
    })
    .join(' · ');
}

export const GraphBenchmark: React.FC = () => {
  const [report, setReport] = useState<BenchmarkReport | null>(null);
  const [isRunning, setIsRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const runBenchmark = async () => {
    setIsRunning(true);
    setError(null);
    try {
      const response = await fetch('/api/v1/research/gdf11/benchmark', {
        method: 'POST',
      });
      if (!response.ok) throw new Error(await readError(response));
      setReport(await response.json());
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : 'The Neo4j graph benchmark failed.'
      );
    } finally {
      setIsRunning(false);
    }
  };

  return (
    <section id="neo4j-graph-benchmark" className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-cyan-300">
            <Network className="h-5 w-5" />
            <h2 className="text-xl font-bold text-slate-100">Neo4j graph benchmark</h2>
          </div>
          <p className="mt-1 text-sm text-slate-400">
            Rebuild the GSE287646 graph from draft evidence and rerun held-out-sample predictions.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <a
            href={neo4jBrowserUrl}
            target="_blank"
            rel="noreferrer"
            className="rounded-lg border border-slate-700 px-4 py-2 text-sm font-medium text-slate-200 transition hover:border-cyan-500/60 hover:text-cyan-200"
          >
            Open Neo4j Browser
          </a>
          <button
            type="button"
            onClick={() => void runBenchmark()}
            disabled={isRunning}
            className="inline-flex items-center gap-2 rounded-lg bg-cyan-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-cyan-500 disabled:cursor-wait disabled:opacity-60"
          >
            {isRunning ? (
              <RefreshCw className="h-4 w-4 animate-spin" />
            ) : report ? (
              <RefreshCw className="h-4 w-4" />
            ) : (
              <Play className="h-4 w-4" />
            )}
            {isRunning ? 'Running benchmark…' : report ? 'Run again' : 'Run Neo4j benchmark'}
          </button>
        </div>
      </div>

      <div className="rounded-2xl border border-amber-500/30 bg-amber-950/20 p-4 text-sm text-amber-100">
        This exploratory benchmark measures normalized marker-transcript estimates, not protein
        rejuvenation. It writes the study projection to Neo4j and queries that graph for
        condition-matched neighbors. The source records remain drafts and are not published.
      </div>

      {error && (
        <div role="alert" className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-950/30 p-3 text-sm text-rose-200">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {!report && !error && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 text-sm text-slate-400">
          Run the benchmark to see the baseline comparison, per-marker performance, and Neo4j graph
          node counts here.
        </div>
      )}

      {report && (
        <div className="space-y-5">
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <MetricCard
              label="Pooled MAE improvement"
              value={formatImprovement(report.mae_improvement_percent)}
              detail={`Macro per-marker: ${formatImprovement(report.macro_average_marker_improvement_percent.mae)}`}
              valueClass={improvementClass(report.mae_improvement_percent)}
            />
            <MetricCard
              label="Pooled RMSE improvement"
              value={formatImprovement(report.rmse_improvement_percent)}
              detail={`Macro per-marker: ${formatImprovement(report.macro_average_marker_improvement_percent.rmse)}`}
              valueClass={improvementClass(report.rmse_improvement_percent)}
            />
            <MetricCard
              label={`${report.study_accession} holdout`}
              value={`${report.sample_count} samples`}
              detail={`${report.measurement_count} marker measurements · ${report.independent_studies} study`}
              valueClass="text-slate-100"
            />
            <MetricCard
              label={`${report.graph_database.engine} graph`}
              value={`${report.graph_database.graph_nodes.measurements} measurements`}
              detail={formatNodeCounts(report.graph_database.graph_nodes)}
              valueClass="text-cyan-200"
            />
          </div>

          <div className="grid gap-5 xl:grid-cols-[1fr_1.2fr]">
            <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
              <div className="mb-4 flex items-center gap-2">
                <Database className="h-4 w-4 text-cyan-300" />
                <h3 className="font-semibold text-slate-100">Held-out prediction comparison</h3>
              </div>
              <p className="mb-4 text-xs text-slate-400">
                Leave-one-sample-out. The graph predictor averages other samples from the same
                condition; no held-out sample measurements are used as neighbors.
              </p>
              <div className="grid grid-cols-2 gap-3">
                <MetricCard
                  label="Training-mean baseline"
                  value={`MAE ${formatMetric(report.baseline.mae)}`}
                  detail={`RMSE ${formatMetric(report.baseline.rmse)}`}
                  valueClass="text-slate-100"
                />
                <MetricCard
                  label="Neo4j condition neighbors"
                  value={`MAE ${formatMetric(report.neo4j_graph.mae)}`}
                  detail={`RMSE ${formatMetric(report.neo4j_graph.rmse)}`}
                  valueClass="text-cyan-200"
                />
              </div>
              <p className="mt-4 text-xs leading-relaxed text-slate-500">{report.scientific_scope}</p>
            </div>

            <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
              <h3 className="mb-4 font-semibold text-slate-100">Per-marker results</h3>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[520px] text-left text-xs">
                  <thead className="text-slate-400">
                    <tr>
                      <th className="pb-2 pr-3">Marker</th>
                      <th className="pb-2 pr-3">Baseline MAE</th>
                      <th className="pb-2 pr-3">Neo4j MAE</th>
                      <th className="pb-2">MAE change</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(report.per_marker).map(([marker, metrics]) => (
                      <tr key={marker} className="border-t border-slate-800 text-slate-200">
                        <td className="py-2 pr-3">{marker}</td>
                        <td className="py-2 pr-3 font-mono">{formatMetric(metrics.baseline.mae)}</td>
                        <td className="py-2 pr-3 font-mono">{formatMetric(metrics.neo4j_graph.mae)}</td>
                        <td className={`py-2 font-mono ${improvementClass(metrics.mae_improvement_percent)}`}>
                          {formatImprovement(metrics.mae_improvement_percent)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="mt-3 text-xs text-slate-500">
                Positive change is lower error. Outcomes use median-ratio normalized RNA-count units.
                Source status: {report.review_status}.
              </p>
            </div>
          </div>

          <p className="text-xs text-slate-500">
            This is a graph-neighbor baseline, not a GNN. A GNN is not needed for this comparison;
            training one responsibly requires structure-linked outcomes for multiple proteins across
            independent studies.
          </p>
        </div>
      )}
    </section>
  );
};

interface MetricCardProps {
  label: string;
  value: string;
  detail: string;
  valueClass: string;
}

const MetricCard: React.FC<MetricCardProps> = ({ label, value, detail, valueClass }) => (
  <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
    <p className="text-xs font-medium text-slate-400">{label}</p>
    <p className={`mt-2 text-lg font-bold ${valueClass}`}>{value}</p>
    <p className="mt-1 text-xs leading-relaxed text-slate-500">{detail}</p>
  </div>
);

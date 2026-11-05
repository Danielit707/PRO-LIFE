import React, { useState, useEffect } from 'react';
import { Header } from '../components/header';
import { Viewport3D } from '../components/viewport3D';
import { MetricsOverview } from '../components/metricsOverview';
import { CoordinateInput } from '../components/coordinateInput';
import { ApiInspector } from '../components/apiInspector';
import { MLWorkbench } from '../components/mlWorkbench';
import { GraphBenchmark } from '../components/graphBenchmark';
import { KnowledgeGraphGNNWorkbench } from '../components/kgGnnWorkbench';
import { AtomRecord, GeometryAnalysis } from '../types';
import { SAMPLE_STRUCTURES } from '../data/samples';
import { Cpu } from 'lucide-react';

export const App: React.FC = () => {
  const [serverStatus, setServerStatus] = useState<'connected' | 'checking' | 'error'>('checking');
  const [researchTrainingEnabled, setResearchTrainingEnabled] = useState(false);
  const [coordinates, setCoordinates] = useState<number[][]>([]);
  const [sourceTitle, setSourceTitle] = useState<string>('Synthetic Alpha Helix');
  const [atoms, setAtoms] = useState<AtomRecord[] | undefined>(undefined);
  const [analysis, setAnalysis] = useState<GeometryAnalysis | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [computeTimeMs, setComputeTimeMs] = useState<number | null>(null);
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const [isApiInspectorOpen, setIsApiInspectorOpen] = useState<boolean>(false);

  useEffect(() => {
    fetch('/api/v1/health')
      .then(async (res) => {
        if (!res.ok) throw new Error(`Health check failed with HTTP ${res.status}.`);
        const data: { research_training_enabled?: boolean } = await res.json();
        setResearchTrainingEnabled(data.research_training_enabled === true);
        setServerStatus('connected');
      })
      .catch(() => setServerStatus('error'));
  }, []);

  const calculateGeometry = async (coords: number[][]) => {
    if (!coords || coords.length === 0) return;
    setIsLoading(true);
    setAnalysisError(null);
    setAnalysis(null);
    setComputeTimeMs(null);
    const start = performance.now();

    try {
      const res = await fetch('/api/v1/geometry/analysis', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ coordinates: coords }),
      });

      if (!res.ok) {
        const errorBody = await res.json().catch(() => null);
        throw new Error(
          typeof errorBody?.detail === 'string'
            ? errorBody.detail
            : `Geometry analysis failed with HTTP ${res.status}.`
        );
      }

      const data: GeometryAnalysis = await res.json();
      const end = performance.now();
      setAnalysis(data);
      setComputeTimeMs(Math.round((end - start) * 100) / 100);
    } catch (requestError) {
      setAnalysisError(
        requestError instanceof Error ? requestError.message : 'Geometry analysis failed.'
      );
      setServerStatus('error');
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    const defaultSample = SAMPLE_STRUCTURES.find((s) => s.id === 'helix');
    if (defaultSample && defaultSample.sampleCoords) {
      setCoordinates(defaultSample.sampleCoords);
      setSourceTitle(defaultSample.name);
      calculateGeometry(defaultSample.sampleCoords);
    }
  }, []);

  const handleLoadCoords = (
    newCoords: number[][],
    title: string,
    parsedAtoms?: AtomRecord[]
  ) => {
    setCoordinates(newCoords);
    setSourceTitle(title);
    setAtoms(parsedAtoms);
    calculateGeometry(newCoords);
  };

  return (
    <div id="pro-life-app-root" className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      <Header
        serverStatus={serverStatus}
        onOpenApiDocs={() => setIsApiInspectorOpen(true)}
      />

      <main className="flex-1 max-w-7xl w-full mx-auto p-4 sm:p-6 lg:p-8 flex flex-col gap-6">
        {analysisError && (
          <div role="alert" className="rounded-xl border border-rose-500/30 bg-rose-950/30 p-4 text-sm text-rose-200">
            Geometry analysis failed: {analysisError}
          </div>
        )}
        <div id="structure-status-bar" className="flex flex-wrap items-center justify-between gap-4 p-4 rounded-2xl bg-slate-900/60 border border-slate-800">
          <div className="flex items-center space-x-3">
            <div className="p-2 rounded-xl bg-cyan-500/10 text-cyan-400 border border-cyan-500/20">
              <Cpu className="w-5 h-5" />
            </div>
            <div>
              <div className="text-xs text-slate-400 uppercase tracking-wider font-semibold">
                Active Structure
              </div>
              <div id="active-structure-name" className="text-sm sm:text-base font-bold text-slate-100">
                {sourceTitle}
              </div>
            </div>
          </div>

          <div className="flex items-center space-x-3 text-xs">
            <div className="px-3 py-1.5 rounded-lg bg-slate-800/80 border border-slate-700/80 text-slate-300 font-mono">
              {coordinates.length} Coordinate Points
            </div>
            <button
              id="btn-inspect-api-call"
              onClick={() => setIsApiInspectorOpen(true)}
              className="px-3 py-1.5 rounded-lg bg-cyan-600/20 hover:bg-cyan-600/30 text-cyan-300 border border-cyan-500/40 font-medium transition cursor-pointer"
            >
              Inspect API Payload
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 flex-1">
          <div className="lg:col-span-5 flex flex-col gap-6 order-2 lg:order-1">
            <MetricsOverview
              analysis={analysis}
              isLoading={isLoading}
              computeTimeMs={computeTimeMs}
            />

            <CoordinateInput
              onLoadCoords={handleLoadCoords}
              isLoading={isLoading}
            />
          </div>

          <div className="lg:col-span-7 flex flex-col min-h-[480px] order-1 lg:order-2">
            <Viewport3D
              coordinates={coordinates}
              centroid={analysis ? analysis.centroid : null}
              analysis={analysis}
              atoms={atoms}
            />
          </div>
        </div>

        <GraphBenchmark />
        <KnowledgeGraphGNNWorkbench trainingEnabled={researchTrainingEnabled} />
        <MLWorkbench trainingEnabled={researchTrainingEnabled} />
      </main>

      <ApiInspector
        isOpen={isApiInspectorOpen}
        onClose={() => setIsApiInspectorOpen(false)}
        coordinates={coordinates}
      />
    </div>
  );
};

export default function HomePage() {
  return <App />;
}

/**
 * scenarios.js — data-driven demo presets.
 *
 * A scenario defines the participants on the ring and the
 * assets they publish. 
 */

const fs = require('fs');
const path = require('path');
const { expandRecord } = require('./record');

const SCENARIO_DIR = path.join(__dirname, 'scenarios');
// Scenarios kept outside this repo: one folder per scenario or group of scenarios, each holding
// its scenario files and everything they refer to.
const EXTRA_SCENARIO_DIR = process.env.EXTRA_SCENARIOS_DIR || null;
const DEFAULT_SCENARIO_ID = 'construction-demo';
const RING_RADIUS = 610;

// Same convention the frontend uses (see useDragNodes.js), so loading a scenario
// twice into different dataspaces cannot collide on a primary key.
function scopedId(dataspaceId, baseId) {
    return dataspaceId === 'demo' ? baseId : `${dataspaceId}::${baseId}`;
}

function validationProblems(scenario) {
    const problems = [];
    if (typeof scenario.id !== 'string' || !scenario.id) problems.push('missing "id"');
    if (typeof scenario.name !== 'string' || !scenario.name) problems.push('missing "name"');
    if (!Array.isArray(scenario.participants)) problems.push('"participants" must be an array');
    if (!Array.isArray(scenario.assets)) problems.push('"assets" must be an array');
    if (problems.length > 0) return problems;

    const participantIds = new Set(scenario.participants.map((p) => p.id));
    for (const asset of scenario.assets) {
        if (!participantIds.has(asset.ownerId)) {
            problems.push(`asset "${asset.assetId}" names ownerId "${asset.ownerId}", which is not a participant`);
        }
        if (asset.contentFile !== undefined) {
            if (asset.content !== undefined) {
                problems.push(`asset "${asset.assetId}" has both "content" and "contentFile"`);
            }
            if (!scenarioFile(scenario, asset.contentFile)) {
                problems.push(`asset "${asset.assetId}" contentFile "${asset.contentFile}" does not resolve to a file inside ${scenario.folder}`);
            }
        }
    }

    if (scenario.catalogExport !== undefined) {
        if (!catalogExportFile(scenario)) {
            problems.push(`"catalogExport" does not resolve to a file inside ${scenario.folder}`);
        }
    }

    if (scenario.catalogProfiles !== undefined) {
        if (!Array.isArray(scenario.catalogProfiles) || scenario.catalogProfiles.length === 0) {
            problems.push('"catalogProfiles" must be a non-empty list; the first is the one the catalog uses');
        }
        for (const [i, spec] of (Array.isArray(scenario.catalogProfiles) ? scenario.catalogProfiles : []).entries()) {
            const files = spec?.files;
            if (typeof spec?.profileId !== 'string' || !Array.isArray(files) || files.length === 0) {
                problems.push(`catalogProfiles[${i}] needs a "profileId" and a non-empty "files" list`);
            } else {
                for (const rel of files) {
                    if (!scenarioFile(scenario, rel)) problems.push(`catalogProfiles[${i}] file "${rel}" does not resolve to a file inside ${scenario.folder}`);
                }
            }
            const standard = spec?.dataStandardPath;
            if (standard !== undefined && !(Array.isArray(standard) && standard.length > 0 && standard.every((p) => typeof p === 'string'))) {
                problems.push(`catalogProfiles[${i}].dataStandardPath must be a non-empty list of property IRIs`);
            }
        }
    }
    return problems;
}

function jsonFilesIn(folder) {
    return fs.readdirSync(folder).filter((f) => f.endsWith('.json')).sort().map((f) => path.join(folder, f));
}

function scenarioFiles() {
    if (!EXTRA_SCENARIO_DIR) return jsonFilesIn(SCENARIO_DIR);
    const folders = fs.readdirSync(EXTRA_SCENARIO_DIR, { withFileTypes: true })
        .filter((entry) => entry.isDirectory())
        .map((entry) => path.join(EXTRA_SCENARIO_DIR, entry.name))
        .sort();
    return [...jsonFilesIn(SCENARIO_DIR), ...folders.flatMap(jsonFilesIn)];
}

// Indexing by id rather than resolving a path from one keeps a caller-supplied
// scenario id from reaching the filesystem.
function readScenarios() {
    const byId = new Map();

    for (const file of scenarioFiles()) {
        const scenario = { ...JSON.parse(fs.readFileSync(file, 'utf8')), folder: path.dirname(file) };
        const problems = validationProblems(scenario);
        if (byId.has(scenario.id)) problems.push(`the id "${scenario.id}" is already in use`);
        if (problems.length > 0) {
            throw new Error(`Scenario ${file} is invalid: ${problems.join('; ')}`);
        }
        byId.set(scenario.id, scenario);
    }
    return byId;
}

const scenarios = readScenarios();

function listScenarios() {
    return [...scenarios.values()].map((s) => ({
        id: s.id,
        name: s.name,
        description: s.description || '',
        participantCount: s.participants.length,
        assetCount: s.assets.length,
        participants: s.participants,
    }));
}

function getScenario(id) {
    return scenarios.get(id) || null;
}

function participantName(scenario, participantId) {
    return scenario.participants.find((p) => p.id === participantId)?.name || participantId;
}

// A path is relative to the scenario's own folder, or else to the built-in one, so a scenario
// from outside can use a catalog profile that ships here. One that leaves the folder, or
// names no file, resolves to nothing.
function scenarioFile(scenario, rel) {
    if (typeof rel !== 'string' || !rel) return null;
    for (const folder of [scenario.folder, SCENARIO_DIR]) {
        const resolved = path.resolve(folder, rel);
        if (resolved.startsWith(folder + path.sep) && fs.existsSync(resolved)) return resolved;
    }
    return null;
}

// Each dataspace that loads the scenario gets the export in its own hub.
function catalogExportFile(scenario) {
    return scenarioFile(scenario, scenario.catalogExport);
}

// A content file is stored as written, in whatever text format it holds. Git
// may check it out with CRLF on Windows, and the image copies the checkout, so
// line endings are normalised to keep the stored content the same everywhere.
// Inline content keeps the two-space output it had when it lived in server.js.
function assetContent(scenario, asset) {
    if (asset.contentFile !== undefined) {
        return fs.readFileSync(scenarioFile(scenario, asset.contentFile), 'utf8').replace(/\r\n/g, '\n');
    }
    return JSON.stringify(asset.content ?? {}, null, 2);
}

function toAssetRow(scenario, asset, { dataspaceId, publishedAt }) {
    return {
        asset_id: scopedId(dataspaceId, asset.assetId),
        owner_node_id: scopedId(dataspaceId, asset.ownerId),
        dataspace_id: dataspaceId,
        name: asset.name,
        description: asset.description || '',
        file_name: asset.fileName || '',
        asset_content: assetContent(scenario, asset),
        policy_id: asset.policyId || 'sys-open',
        dcat_fields: asset.dcatFields?.record
            ? { ...asset.dcatFields, record: expandRecord(asset.dcatFields.record) }
            : (asset.dcatFields || {}),
        published_at: publishedAt,
    };
}

// Participants are spread evenly around the ring; the frontend lets the user
// drag them afterwards, so these are only starting positions.
function toNodeRow(participant, { dataspaceId, index, total }) {
    const angle = ((90 + (index * 360) / total) * Math.PI) / 180;
    return {
        node_id: scopedId(dataspaceId, participant.id),
        name: participant.name,
        x: Math.cos(angle) * RING_RADIUS,
        y: Math.sin(angle) * RING_RADIUS,
        metadata: {
            ...(participant.credentials || {}),
            bpn: participant.bpn || '',
            dataspaceId,
            location: participant.location || '',
            domain: participant.domain || '',
            roles: participant.roles || { provider: true, consumer: true },
            ontologies: participant.ontologies || [],
            dataCategories: participant.dataCategories || [],
            formats: participant.formats || [],
            tags: participant.tags || [],
        },
    };
}

module.exports = {
    DEFAULT_SCENARIO_ID,
    listScenarios,
    getScenario,
    participantName,
    catalogExportFile,
    scenarioFile,
    scopedId,
    toAssetRow,
    toNodeRow,
};

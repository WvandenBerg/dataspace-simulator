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
            const file = scenarioFile(asset.contentFile);
            if (!file || !fs.existsSync(file)) {
                problems.push(`asset "${asset.assetId}" contentFile "${asset.contentFile}" does not resolve to a file inside ${SCENARIO_DIR}`);
            }
        }
    }

    // One agent for now: an object, not a list. Several would arrive as a
    // separate `agents` list, so this shape does not have to change for them.
    if (scenario.agent !== undefined) {
        const agent = scenario.agent;
        if (agent === null || typeof agent !== 'object' || Array.isArray(agent)) {
            problems.push('"agent" must be an object with "participantId" and "mission"');
        } else {
            if (!participantIds.has(agent.participantId)) {
                problems.push(`agent names participantId "${agent.participantId}", which is not a participant`);
            }
            if (typeof agent.mission !== 'string' || !agent.mission.trim()) {
                problems.push('agent needs a non-empty "mission"');
            }
        }
    }

    // Agents run from outside (e.g. OpenCode). The expert knowledge and expected outcome files
    // are for the people running and checking them; nothing serves them to an agent.
    if (scenario.agents !== undefined) {
        if (!Array.isArray(scenario.agents)) {
            problems.push('"agents" must be a list');
        } else {
            const seen = new Set();
            for (const [i, agent] of scenario.agents.entries()) {
                if (!participantIds.has(agent?.participantId)) {
                    problems.push(`agents[${i}] names participantId "${agent?.participantId}", which is not a participant`);
                } else if (seen.has(agent.participantId)) {
                    problems.push(`agents[${i}]: participant "${agent.participantId}" has more than one agent`);
                }
                seen.add(agent?.participantId);
                if (typeof agent?.mission !== 'string' || !agent.mission.trim()) {
                    problems.push(`agents[${i}] needs a non-empty "mission"`);
                }
                for (const key of ['expertKnowledge', 'expectedOutcome']) {
                    if (agent?.[key] !== undefined && !fs.existsSync(scenarioFile(agent[key]) || '')) {
                        problems.push(`agents[${i}].${key} does not resolve to a file inside ${SCENARIO_DIR}`);
                    }
                }
            }
        }
    }

    if (scenario.sthSeed !== undefined) {
        if (!Array.isArray(scenario.sthSeed) || scenario.sthSeed.length === 0) {
            problems.push('"sthSeed" must be a non-empty list of files');
        } else {
            for (const rel of scenario.sthSeed) {
                if (!fs.existsSync(scenarioFile(rel) || '')) {
                    problems.push(`sthSeed file "${rel}" does not resolve to a file inside ${SCENARIO_DIR}`);
                }
            }
        }
    }

    // What a participant's people know, for the person playing its expert and for checking a run;
    // like the agents' files, nothing serves these to an agent.
    for (const participant of scenario.participants) {
        for (const key of ['expertKnowledge', 'expectedOutcome']) {
            if (participant[key] !== undefined && !fs.existsSync(scenarioFile(participant[key]) || '')) {
                problems.push(`participant "${participant.id}" ${key} does not resolve to a file inside ${SCENARIO_DIR}`);
            }
        }
        if (participant.declaredModel !== undefined) {
            const files = participant.declaredModel;
            if (!Array.isArray(files) || files.length === 0) {
                problems.push(`participant "${participant.id}" declaredModel must be a non-empty list of files`);
            } else {
                for (const rel of files.filter((f) => !fs.existsSync(scenarioFile(f) || ''))) {
                    problems.push(`participant "${participant.id}" declaredModel file "${rel}" does not resolve to a file inside ${SCENARIO_DIR}`);
                }
            }
        }
    }

    if (scenario.catalogExport !== undefined) {
        const file = catalogExportFile(scenario);
        if (!file || !fs.existsSync(file)) {
            problems.push(`"catalogExport" does not resolve to a file inside ${SCENARIO_DIR}`);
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
                    const file = scenarioFile(rel);
                    if (!file || !fs.existsSync(file)) problems.push(`catalogProfiles[${i}] file "${rel}" does not resolve to a file inside ${SCENARIO_DIR}`);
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

// Indexing by id rather than resolving a path from one keeps a caller-supplied
// scenario id from reaching the filesystem.
function readScenarios() {
    const byId = new Map();
    const files = fs.readdirSync(SCENARIO_DIR).filter((f) => f.endsWith('.json')).sort();

    for (const file of files) {
        const scenario = JSON.parse(fs.readFileSync(path.join(SCENARIO_DIR, file), 'utf8'));
        const problems = validationProblems(scenario);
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
        agent: s.agent ? { participantId: s.agent.participantId, mission: s.agent.mission } : null,
    }));
}

// The agent participant as it exists in one dataspace, under its scoped node id.
function agentFor(scenario, dataspaceId) {
    if (!scenario?.agent) return null;
    return {
        participantId: scopedId(dataspaceId, scenario.agent.participantId),
        name: participantName(scenario, scenario.agent.participantId),
        mission: scenario.agent.mission,
    };
}

function getScenario(id) {
    return scenarios.get(id) || null;
}

function participantName(scenario, participantId) {
    return scenario.participants.find((p) => p.id === participantId)?.name || participantId;
}

// A path that would leave the scenario directory resolves to nothing.
function scenarioFile(rel) {
    if (typeof rel !== 'string' || !rel) return null;
    const resolved = path.resolve(SCENARIO_DIR, rel);
    return resolved.startsWith(SCENARIO_DIR + path.sep) ? resolved : null;
}

// Each dataspace that loads the scenario gets the export in its own hub.
function catalogExportFile(scenario) {
    return scenarioFile(scenario.catalogExport);
}

// A content file is stored as written, in whatever text format it holds. Git
// may check it out with CRLF on Windows, and the image copies the checkout, so
// line endings are normalised to keep the stored content the same everywhere.
// Inline content keeps the two-space output it had when it lived in server.js.
function assetContent(asset) {
    if (asset.contentFile !== undefined) {
        return fs.readFileSync(scenarioFile(asset.contentFile), 'utf8').replace(/\r\n/g, '\n');
    }
    return JSON.stringify(asset.content ?? {}, null, 2);
}

function toAssetRow(asset, { dataspaceId, publishedAt }) {
    return {
        asset_id: scopedId(dataspaceId, asset.assetId),
        owner_node_id: scopedId(dataspaceId, asset.ownerId),
        dataspace_id: dataspaceId,
        name: asset.name,
        description: asset.description || '',
        file_name: asset.fileName || '',
        asset_content: assetContent(asset),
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
    agentFor,
    participantName,
    catalogExportFile,
    scenarioFile,
    scopedId,
    toAssetRow,
    toNodeRow,
};

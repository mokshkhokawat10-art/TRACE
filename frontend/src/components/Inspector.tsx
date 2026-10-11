// Inspector parts shared by Architecture, Source, Symbols and AI Investigation: the entity header,
// in/out counts, signature, and the relationship groups ("→ Calls", "← Called by"...). Every item is
// a graph edge the backend returned.

import { useState } from "react";
import { degreeOf, relationGroups, type Entity, type RepoModel } from "../model/repoModel";
import { useActions } from "../state/actions";
import { Icon } from "./Icon";
import { KIND, displayName, fullLocation, kindLabel, shortLocation } from "./kinds";

export function EntityHeader({ entity, size = "md" }: { entity: Entity; size?: "sm" | "md" }) {
  const kind = KIND[entity.kind];
  return (
    <div className={`ins-head ins-head--${size}`}>
      <span className="ins-head__tile" style={{ color: kind.color }}><Icon name={kind.icon} size={size === "sm" ? 14 : 16} /></span>
      <div className="ins-head__text">
        <div className="ins-head__name">{displayName(entity)}</div>
        <div className="ins-head__loc">{kindLabel(entity)}{fullLocation(entity) ? <> · <span className="mono">{fullLocation(entity)}</span></> : null}</div>
      </div>
    </div>
  );
}

export function CountPair({ model, entity }: { model: RepoModel; entity: Entity }) {
  const { inN, outN } = degreeOf(model, entity.id);
  return (
    <div className="count-pair">
      <div><div className="count-pair__n" style={{ color: "var(--t67)" }}>{inN}</div><div className="count-pair__l">incoming</div></div>
      <div><div className="count-pair__n" style={{ color: "var(--t5)" }}>{outN}</div><div className="count-pair__l">outgoing</div></div>
    </div>
  );
}

/** The real signature from the analysis: name(parameters) -> return type, plus decorators. */
export function Signature({ entity }: { entity: Entity }) {
  if (!entity.signature && !entity.decorators.length) return null;
  return (
    <div className="sig-box">
      {entity.decorators.map((decorator) => <div key={decorator} className="sig-box__dec">@{decorator}</div>)}
      {entity.signature && <div>{entity.label}{entity.signature}</div>}
    </div>
  );
}

export function ExternalFacts({ entity }: { entity: Entity }) {
  if (entity.kind !== "external" && entity.kind !== "unresolved") return null;
  if (entity.kind === "unresolved") {
    return (
      <div className="ins-note">
        <Icon name="alert" size={13} style={{ flex: "none", marginTop: 2 }} />
        <span>TRACE found an import of <span className="mono">{entity.label}</span>
          {entity.file ? <> in <span className="mono">{entity.file}{entity.line ? `:${entity.line}` : ""}</span></> : null} but could
          not resolve its target statically, so it is not linked.</span>
      </div>
    );
  }
  return (
    <div className="ins-facts">
      <div className="ins-facts__row"><span>Imported as</span><span className="mono">{entity.names.slice(0, 3).join(", ")}{entity.names.length > 3 ? ` +${entity.names.length - 3}` : ""}</span></div>
      <div className="ins-facts__row"><span>Version</span><span className="mono" style={{ color: "var(--t24)" }}>not reported by TRACE</span></div>
    </div>
  );
}

const PAGE = 40;

export function RelationGroups({ model, entity, direction, onPick, exclude = [] }: {
  model: RepoModel; entity: Entity; direction: "out" | "in"; onPick: (id: string) => void; exclude?: string[];
}) {
  const { openSource, entityMenu } = useActions();
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const groups = relationGroups(model, entity.id, direction).filter((group) => !exclude.includes(group.type));
  return (
    <>
      {groups.map((group) => {
        const all = expanded[group.type];
        const items = all ? group.items : group.items.slice(0, PAGE);
        return (
          <div key={group.type} className={`rel-group rel-group--${direction}`}>
            <div className="rel-group__head"><span>{direction === "out" ? "→" : "←"} {group.label}</span><span>{group.items.length}</span></div>
            {items.map(({ entity: item, link }) => (
              <button key={`${link.id}-${item.id}`} type="button" className="rel-item"
                      onClick={() => onPick(item.id)} onDoubleClick={() => openSource(item.id)}
                      onContextMenu={(event) => { event.preventDefault(); entityMenu(item, event.clientX, event.clientY); }}
                      title={link.lines.length ? `${link.raw.join(", ")} · line ${link.lines.slice(0, 6).join(", ")}` : link.raw.join(", ")}>
                <Icon name={KIND[item.kind].icon} size={11} style={{ color: KIND[item.kind].color, flex: "none" }} />
                <span className="rel-item__label">{displayName(item)}</span>
                <span className="rel-item__loc">{shortLocation(item)}</span>
              </button>
            ))}
            {group.items.length > PAGE && (
              <button type="button" className="rel-more" onClick={() => setExpanded((current) => ({ ...current, [group.type]: !all }))}>
                {all ? "Show fewer" : `Show all ${group.items.length}`}
              </button>
            )}
          </div>
        );
      })}
    </>
  );
}

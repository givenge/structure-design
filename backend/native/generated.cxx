// Created on: 1995-10-27
// Created by: Yves FRICAUD
// Copyright (c) 1995-1999 Matra Datavision
// Copyright (c) 1999-2014 OPEN CASCADE SAS
//
// This file is part of Open CASCADE Technology software library.
//
// This library is free software; you can redistribute it and/or modify it under
// the terms of the GNU Lesser General Public License version 2.1 as published
// by the Free Software Foundation, with special exception defined in the file
// OCCT_LGPL_EXCEPTION.txt. Consult the file LICENSE_LGPL_21.txt included in OCCT
// distribution for complete text of the license and disclaimer of any warranty.
//
// Alternatively, this file may be used under the terms of Open CASCADE
// commercial license or contractual agreement.

// Modified: enumerate all formal edge-image endpoint repeats and deduplicate Generated Vertices.

#include <BRepOffset_MakeOffset.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Iterator.hxx>
#include <TopExp.hxx>

const TopTools_ListOfShape& BRepOffset_MakeOffset::Generated(const TopoDS_Shape& theS)
{
  myGenerated.Clear();
  const TopAbs_ShapeEnum aType = theS.ShapeType();
  switch (aType)
  {
    case TopAbs_VERTEX: {
      if (myAnalyse.HasAncestor(theS))
      {
        TopTools_MapOfShape            aMFence, aMGenerated;
        const TopTools_ListOfShape&    aLA = myAnalyse.Ancestors(theS);
        TopTools_ListOfShape::Iterator itLA(aLA);
        for (; itLA.More(); itLA.Next())
        {
          const TopoDS_Shape& aE = itLA.Value();
          if (!myInitOffsetEdge.HasImage(aE))
            continue;
          TopTools_ListOfShape aLEIm;
          myInitOffsetEdge.LastImage(aE, aLEIm);
          TopTools_ListOfShape::Iterator itLEIm(aLEIm);
          for (; itLEIm.More(); itLEIm.Next())
          {
            TopoDS_Iterator itV(itLEIm.Value());
            for (; itV.More(); itV.Next())
            {
              if (!aMFence.Add(itV.Value()) && aMGenerated.Add(itV.Value()))
              {
                myGenerated.Append(itV.Value());
              }
            }
          }
        }
      }
    }
      Standard_FALLTHROUGH
    case TopAbs_EDGE: {
      if (myInitOffsetEdge.HasImage(theS))
      {
        myInitOffsetEdge.LastImage(theS, myGenerated);
      }
    }
      Standard_FALLTHROUGH
    case TopAbs_FACE: {
      TopoDS_Shape        aS        = theS;
      const TopoDS_Shape* aPlanface = myFacePlanfaceMap.Seek(aS);
      if (aPlanface)
        aS = TopoDS::Face(*aPlanface);

      if (!myFaces.Contains(aS) && myInitOffsetFace.HasImage(aS))
      {
        myInitOffsetFace.LastImage(aS, myGenerated);

        if (!myFaces.IsEmpty())
        {
          // Reverse generated shapes in case of small solids.
          // Useful only for faces without influence on others.
          TopTools_ListIteratorOfListOfShape it(myGenerated);
          for (; it.More(); it.Next())
            it.ChangeValue().Reverse();
        }
      }
      break;
    }
    case TopAbs_SOLID: {
      if (theS.IsSame(myShape))
        myGenerated.Append(myOffsetShape);
      break;
    }
    default:
      break;
  }

  if (myResMap.IsEmpty())
    TopExp::MapShapes(myOffsetShape, myResMap);

  for (TopTools_ListOfShape::Iterator it(myGenerated); it.More();)
  {
    if (myResMap.Contains(it.Value()))
      it.Next();
    else
      myGenerated.Remove(it);
  }

  return myGenerated;
}

